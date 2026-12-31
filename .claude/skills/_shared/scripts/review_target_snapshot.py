"""Collect and freeze Git review targets without changing the worktree or index."""

import argparse
from contextlib import ExitStack
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple


class SnapshotError(Exception):
    """The selected review input could not be captured."""


class Change(NamedTuple):
    status: str
    before: bytes | None
    after: bytes | None
    before_mode: str
    after_mode: str


@lru_cache(maxsize=1)
def git_executable():
    name = "git.exe" if os.name == "nt" else "git"
    for directory in map(Path, os.get_exec_path()):
        if directory.is_absolute():
            candidate = directory / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
    raise SnapshotError("Git executable not found in absolute PATH entries")


def git(repo, *args):
    result = subprocess.run(
        [git_executable(), "--no-optional-locks", "--no-replace-objects", "--literal-pathspecs", "-c",
         "core.fsmonitor=false", *args],
        cwd=repo, input=b"", capture_output=True, check=False,
    )
    if result.returncode:
        raise SnapshotError(f"git {args[0]} failed ({result.returncode})")
    return result.stdout


def revision(repo, ref):
    return git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def path_name(raw):
    name = raw.decode("utf-8")
    path = PurePosixPath(name)
    if (name in {"", "."} or path.is_absolute() or path.as_posix() != name
            or ".." in path.parts or Path(name).drive or chr(92) in name):
        raise SnapshotError("invalid Git path")
    return name


def scope_path(repo, value):
    if value is None:
        return None
    path = Path(value)
    if ".." in path.parts or (path.drive and not path.is_absolute()):
        raise SnapshotError("review scope is outside the repository")
    if path.is_absolute():
        try:
            path = path.relative_to(repo)
        except ValueError as exc:
            raise SnapshotError("review scope is outside the repository") from exc
    return None if path == Path(".") else path_name(path.as_posix().encode("utf-8"))


def output_path(repo, value):
    """Resolve links and ".." first, then accept only paths below the .tmp folder of the reviewed repo."""
    path = Path(os.path.realpath(value))
    root = repo / ".tmp"
    if path == root or not path.is_relative_to(root):
        raise SnapshotError(f"snapshot output {path} must be under {root}")
    return path


def windows_handle_path(fd):
    import ctypes
    import msvcrt
    from ctypes import wintypes

    get_final_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    get_final_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    get_final_path.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    size = get_final_path(msvcrt.get_osfhandle(fd), buffer, len(buffer), 0)
    if not 0 < size < len(buffer):
        raise SnapshotError("could not verify the opened file path")
    separator = chr(92)
    extended = separator * 2 + "?" + separator
    unc = extended + "UNC" + separator
    value = buffer.value
    if value.startswith(unc):
        return Path(separator * 2 + value[len(unc):])
    return Path(value.removeprefix(extended))


def lock_windows_path(repo, path, handles):
    """Hold the file against writes, renames and deletion, and its folders against renames.

    Other files in those folders stay writable, so other sessions can keep saving there.
    """
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    info = kernel.GetFileInformationByHandleEx
    info.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    info.restype = wintypes.BOOL
    # With attribute access alone Windows ignores the share mode, so read access is requested too.
    file_read_data, file_read_attributes = 0x01, 0x80
    share_read, share_write, open_existing = 1, 2, 3
    no_follow, directory_access, attribute_tag_info = 0x00200000, 0x02000000, 9
    invalid_handle = wintypes.HANDLE(-1).value
    relative_parts = path.relative_to(repo).parts
    for length in range(len(relative_parts) + 1):
        component = repo.joinpath(*relative_parts[:length])
        share = share_read if component == path else share_read | share_write
        handle = create(str(component), file_read_data | file_read_attributes, share, None,
                        open_existing, no_follow | directory_access, None)
        if handle == invalid_handle:
            code = ctypes.get_last_error()
            raise OSError(None, ctypes.FormatError(code), str(component), code)
        handles.callback(close, handle)
        attributes = (wintypes.DWORD * 2)()
        if not info(handle, attribute_tag_info, attributes, ctypes.sizeof(attributes)):
            raise ctypes.WinError(ctypes.get_last_error())
        file_attributes, reparse_tag = attributes
        if file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            if component == path and reparse_tag == stat.IO_REPARSE_TAG_SYMLINK:
                return True
            raise SnapshotError("worktree path contains a redirected component")
    if file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
        raise SnapshotError("worktree target is a directory")
    return False


def worktree_file(repo, name):
    path = repo / name
    with ExitStack() as handles:
        if os.name == "nt":
            if lock_windows_path(repo, path, handles):
                return os.fsencode(os.readlink(path)), "120000"
            fd = os.open(path, os.O_RDONLY | os.O_BINARY)
            handles.callback(os.close, fd)
            if windows_handle_path(fd) != path:
                raise SnapshotError("opened worktree path changed")
        else:
            parts = PurePosixPath(name).parts
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = os.open(repo, flags)
            handles.callback(os.close, directory)
            for part in parts[:-1]:
                directory = os.open(part, flags, dir_fd=directory)
                handles.callback(os.close, directory)
            leaf = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
            if stat.S_ISLNK(leaf.st_mode):
                return os.fsencode(os.readlink(parts[-1], dir_fd=directory)), "120000"
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            handles.callback(os.close, fd)
        file_mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(file_mode):
            raise SnapshotError("opened worktree target is not a regular file")
        with open(fd, "rb", closefd=False) as opened:
            return opened.read(), "100755" if file_mode & stat.S_IXUSR and os.name != "nt" else "100644"


def included(name, include):
    path = PurePosixPath(name)
    if include == "ops":
        return path.parts[0] == ".script" and path.suffix == ".py"
    if include == "tests":
        return (path.name.startswith("test_") and path.suffix == ".py"
                or path.name.endswith((".test.ts", ".test.tsx", ".test.js", ".test.jsx")))
    return True


def object_bytes(repo, mode, oid):
    if mode == "160000":
        return f"Subproject commit {oid}\n".encode("ascii")
    return git(repo, "cat-file", "blob", oid)


def worktree_gitlink(repo, base, name):
    patch = git(repo, "diff", "--submodule=short", "--no-ext-diff",
                "--no-textconv", base, "--", name)
    marker = b"+Subproject commit "
    matches = [line[1:] for line in patch.splitlines() if line.startswith(marker)]
    if len(matches) != 1:
        raise SnapshotError("could not fix the worktree submodule reference")
    return matches[0] + b"\n"


def changes(repo, mode, base, tip, path_filter, include):
    pathspec = ["--", path_filter] if path_filter else ["--"]
    refs = [base]
    if mode == "index":
        refs.insert(0, "--cached")
    elif mode == "commit":
        refs.append(tip)

    fields = git(repo, "diff", "--raw", "--no-abbrev", "--no-renames", "--no-ext-diff",
                 "--no-textconv", "-z", *refs, *pathspec).split(b"\0")[:-1]
    if len(fields) % 2:
        raise SnapshotError("unexpected Git change list")
    entries = {}
    for raw_header, raw_name in zip(fields[::2], fields[1::2]):
        before_mode, after_mode, before_oid, after_oid, status = (
            raw_header.decode("ascii").removeprefix(":").split()
        )
        name = path_name(raw_name)
        if not included(name, include):
            continue
        if status not in {"A", "D", "M", "T"}:
            raise SnapshotError("unsupported Git change status")
        before = None if status == "A" else object_bytes(repo, before_mode, before_oid)
        after = None
        if status != "D":
            if mode == "worktree":
                if after_mode == "160000":
                    after = worktree_gitlink(repo, base, name)
                else:
                    after, captured_mode = worktree_file(repo, name)
                    if captured_mode == "120000" and after_mode != "120000":
                        raise SnapshotError("worktree target became a link")
            else:
                after = object_bytes(repo, after_mode, after_oid)
        entries[name] = Change(status, before, after, before_mode, after_mode)
    if mode == "worktree":
        raw_names = git(repo, "ls-files", "--others", "--exclude-standard", "-z", *pathspec)
        for raw_name in raw_names.split(b"\0")[:-1]:
            name = path_name(raw_name)
            if not included(name, include):
                continue
            if name in entries and entries[name].status != "D":
                raise SnapshotError("worktree target changed while it was being listed")
            entry = entries.get(name)
            after, after_mode = worktree_file(repo, name)
            if entry and entry.before == after and entry.before_mode == after_mode:
                del entries[name]
            else:
                entries[name] = Change("M" if entry else "A", entry.before if entry else None,
                                       after, entry.before_mode if entry else "000000", after_mode)
    return entries


def commit_mode(repo, tip):
    parents = git(repo, "rev-list", "--parents", "-n", "1", tip).decode().split()
    base = (parents[1] if len(parents) > 1
            else git(repo, "hash-object", "-t", "tree", "--stdin").decode().strip())
    return ("commit", base, tip)


COMBINED_MODES = {
    "changes": ("worktree", "index"),
    "index-and-commit": ("index", "commit"),
    "worktree-and-commit": ("worktree", "commit"),
    "all-changes": ("commit", "index", "worktree"),
}


def select_modes(repo, args):
    if args.mode == "commit":
        return [commit_mode(repo, revision(repo, args.commit or "HEAD"))]
    if args.mode == "branch":
        tip = revision(repo, args.commit)
        base = git(repo, "merge-base", revision(repo, "main"), tip).decode().strip()
        return [("commit", base, tip)]
    if args.mode == "range":
        return [("commit", revision(repo, args.base), revision(repo, args.commit))]
    head = revision(repo, "HEAD")
    modes = COMBINED_MODES.get(args.mode, (args.mode,))
    return [commit_mode(repo, head) if mode == "commit" else (mode, head, None) for mode in modes]


def capture(repo, modes, path_filter, include):
    cause = "it changed while being read"
    for attempt in range(2):
        if attempt:
            time.sleep(0.5)
        try:
            first = [changes(repo, *mode, path_filter, include) for mode in modes]
            second = [changes(repo, *mode, path_filter, include) for mode in modes]
            if first == second:
                return second
        except (SnapshotError, OSError) as exc:
            cause = str(exc)
    raise SnapshotError(f"review input could not be fixed ({cause}); retry with a stable worktree and index")


def save(output, modes, snapshots):
    if output.exists():
        raise SnapshotError("snapshot output already exists")
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".review-snapshot-") as temp:
        folder = Path(temp) / "snapshot"
        folder.mkdir()
        blobs = folder / "blobs"
        blobs.mkdir()
        manifest = []
        for (mode, base, tip), snapshot in zip(modes, snapshots):
            entries = []
            for name, change in sorted(snapshot.items()):
                versions = {}
                for label, data, file_mode in (
                    ("before", change.before, change.before_mode),
                    ("after", change.after, change.after_mode),
                ):
                    if data is None:
                        versions[label] = None
                        continue
                    digest = hashlib.sha256(data).hexdigest()
                    relative = f"blobs/{digest}"
                    (folder / relative).write_bytes(data)
                    versions[label] = {"file": relative, "sha256": digest, "mode": file_mode}
                entries.append({"path": name, "status": change.status, **versions})
            manifest.append({"mode": mode, "base": base, "tip": tip, "entries": entries})
        (folder / "manifest.json").write_text(
            json.dumps({"modes": manifest}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        folder.rename(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--output", required=True, type=Path,
                        help="a new path below the .tmp folder of the reviewed repository")
    parser.add_argument("--mode", choices=[*COMBINED_MODES, "worktree", "index", "commit", "branch", "range"],
                        default="changes")
    parser.add_argument("--commit")
    parser.add_argument("--base")
    parser.add_argument("--path")
    parser.add_argument("--include", choices=["tests", "ops"])
    args = parser.parse_args()
    if (args.mode in {"branch", "range"} and not args.commit
            or args.mode == "range" and not args.base):
        parser.error("branch and range require --commit; range also requires --base")
    try:
        repo = Path(git(args.repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve()
        output = output_path(repo, args.output)
        modes = select_modes(repo, args)
        snapshots = capture(repo, modes, scope_path(repo, args.path), args.include)
        save(output, modes, snapshots)
    except (SnapshotError, OSError, ValueError) as exc:
        print(f"Review input incomplete: {exc}", file=sys.stderr)
        return 1
    print(output / "manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
