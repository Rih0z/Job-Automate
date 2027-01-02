# 手順 6 の細部: 読み手テストと、観点の判定

[SKILL.md](../SKILL.md) の手順 6 の (a) か (b) を始める前に読む。番号は SKILL.md の (a)・(b) の番号と同じ。

## (a) 読み手テスト

1. リポジトリの外に `mktemp -d` で空の一時ディレクトリ（OS の一時フォルダの下など。文書の元のリポジトリを親に持たない場所）を作り、渡す物の写しだけを置く。要約の回は要約だけ、全文の回は文書全体。HTML は表示の文字（タグを除いた本文と図表の文字）か screenshot を写しにする。問いのファイルも同じ所に置く（正答は置かない）。Windows では、一時ディレクトリの path に短縮形（`~1` を含む名前）を使わない（読み手が file を読めず、その回が未完了になる）。
2. そのディレクトリをカレントにして起動する。形は `cd {一時ディレクトリ} && claude -p --restricted --safe-mode --strict-mcp-config --tools Read --no-session-persistence --output-format stream-json --verbose "{問いのファイルと文書の写しを読み、各問いに、文書から読めることで答える。問いが聞いていることを推測で補った所、文書から分からない所は、その問いの答えの中に「推測」「分からない」と書く。問いの外で気づいた分からない所は、各問いの答えに混ぜず、最後の「問いの外」の節にだけ書く}"`。分離の考え方は [review-snapshot-reader.md](../../_shared/review-snapshot-reader.md)。
3. 記録の「読み込まれた指示」の欄（loaded_instructions）は、起動の出力（stream-json の init の行の tools・skills と、tool_use で読んだ file）から書く。組み込みの skill は safe-mode でも一覧に出るので問題にしない。init の行の cwd が一時ディレクトリでない、repo・利用者の CLAUDE.md や skill が読み込まれた、または写し以外の file を読んだ回は、文脈を持たない読み手にならないので、やり直す。
4. 問いが聞いていること（正答の要素と、問いの文が直接求める中身）について「推測」「分からない」と書いた答えは、答えの値が合っていても fail にする（文書から読めなかった証拠）。「問いの外」の節と、問いが聞いていない付け足しの推測は合否に入れず、記録の doc_findings に残す。どこまでが問いの範囲かは照合役（5）が決め、作者は決めない。
5. 照合は作者でなく、問いを固めたエージェントか第三のエージェントが行う。Q1 が正答と同じ意味で、全問が正しければ合格。正答が問いの文より狭い時（例: 「それぞれ」を聞くのに対応を書いていない）は、照合役が source から正答を問いに合わせて足してから照合し、足したことを記録に書く（作者は正答を直さない）。
6. 外れた問いの所を直し、要約を読み直し、もう一度回す（回数で止めない）。何度直しても外れる時は、問いの正答か核心の決め方を疑い、手順 1〜2 に戻る。
7. 一時ディレクトリは、合否にかかわらず、終わったら `rm -r {一時ディレクトリ}` で消す（途中で失敗した時も消す）。写しを置くコマンド（この (a) の 1）、`claude -p` の起動（(a) の 2。`cd` を伴う）、この削除の 3 つは、allowed-tools の事前の許可に入れていない。Bash のコマンドで repo の外へ書く・外で動かす・外の物を消す操作を自動で通さないためで、毎回利用者の許可を取る（Write は事前の許可にあるので、Write で作る file はこの扱いに入らない）。
8. `claude -p` が起動しない・認証に失敗する・途中で止まった時は、その回を未完了として記録し（原因の出力の 1 行を残す）、合格にしない。直せない時は利用者に伝える。

## (b) 観点の判定と、本質の票

1. doc-practices の `ext.must_pass` が true の観点のうちこの skill の組（technical-documentation.doc-01〜151 の必須の観点と technical-documentation.doc-152〜155）。返す形は観点ごとに `{"id", "result": "pass" | "fail" | "na", "reason", "evidence": "{file}:{line} の引用"}`（na は理由が必須）。technical-documentation.doc-156〜165 は推奨で、満たさない時は理由を残す。報告書と、検証・比較・調査の結果の文書では、business-reporting.json も渡し、6 項目を同じ形（`id` は項目の ID）で判定する（手順 5 と同じく、ブログ記事は除く）。6 項目は推奨で、technical-documentation.doc-156〜165 と同じ扱いにする。
   - 記事の時に足す物: 記事や解説では W1〜W8（`criteria/writing-process.json`）を、「ブログ記事を書く時」の節を当てる記事では `stage` に check を含む BA（`criteria/blog-article-rules.json`）も、同じ形で判定する（`id` は `W1`・`BA-02`）。W9 は (c) の文体の点検の後に当てるので、ここでは判定しない。`practices` の項目は、カタログの文と check を読ませて照らす。
     - 渡す材料: 2 つの JSON と引き先のカタログ、message-plan と check_message_plan.py の出力、字数（count_body_chars.py か `length.count_how` で数えた値）、check_essence.py と check_concision.py の検査の出力、記事の記録（分けない理由、過去の記事を検索した結果、質問への調査を入れるかの判定）。作れる材料は作って渡す。道具か file が無くて作れない時だけ、その番号を na にし、理由に「未実施」と無い物の名前を書く。
     - BA の fail は、直すまで確定しない。字数の目安を超えただけでは fail にせず、規則の `applies_to`・`exceptions`・`when_not_split` に当たる物は na にする。W の fail は、直すか、直さない理由を残す。
2. 本質の票。概念ごとに「伝わる / 弱い / 伝わらない」と重複、事実ごとに「合う / 合わない / 確かめられない」を、引用つきで判定する。手順 0 の検査で `--article`・`--ledger` を渡せなかった時は、[essence.md](essence.md) の「検査」に挙げた 7 つも、essence.json と本文を見比べて判定する。

事実の判定はここでは essence.json の `facts` だけを、書いてある根拠（`evidence`）と照らす。本文の主張の全部を実物と照らすのは (c) の事実の照合で、見る範囲が違うのでどちらも省かない。同じエージェントに 1 回で頼んでよいが、両方の材料（essence.json と根拠、本文と実物）を渡し、結果を分けて残す。

fail・「弱い」・「伝わらない」・「合わない」・「確かめられない」があれば直す（推奨の観点の fail は、直すか、直さない理由を残す）。結果は、読み手テストの記録と同じ所に `{日付}-{文書名}-viewpoints.json` として置く。1 は `results`、2 は `essence_review` に `{"concepts": [{"id", "result", "evidence"}], "facts": [同じ形], "repeats": [{"concept", "where", "quote", "note"}], "manual_checks": [{"item", "result": "pass" | "fail" | "na", "reason"}]}` の形で書く。
