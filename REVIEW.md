# Review rules

Report a break of a rule below as a finding, with the file and line.

## Tests

- Every changed behaviour has a test that fails if that behaviour breaks: the normal case, the boundaries, bad input and the failure path. Name each missing case.
- A test that cannot fail is a finding: it checks a constant, a return value that never changes, or a result against itself.
- Expected values are worked out separately from the code under test, not copied from its output.
- A test does not depend on order, time, the network or state left by another test.

## Operations scripts

- Running the script a second time gives the same result.
- A system file is backed up, or can be put back, before the script changes it. The script can return to the old state when a step fails.
- A new configuration is checked before the service is restarted.
- The script ends by checking that what it set up works, and does not report success before that.

## Size of the change

- Nothing is there on a guess: no unused function, argument, option or branch, no abstraction with a single use, no cache or layer without a reason written in the code, the documents or the commit message. Report each one separately, and suggest removing it rather than adding a test for it.
