# Synthetic test error analysis

The evaluation uses 296 model-generated, human-batch-reviewed requests
against a frozen catalog of 795 recordings. Four unresolved requests were
withheld before scoring.

MiniLM Top-1 accuracy is 88/96 for EN/EN, 64/100 for EN/ES, and 42/100
for ES/ES. Fuzzy matching scores 80/96, 85/100, and 80/100 respectively.

The two Spanish-title conditions use the same target recordings and
request counts per target, with independently generated wording.
MiniLM has a 22-percentage-point accuracy gap between these conditions;
fuzzy matching has a 5-point gap.

Of MiniLM's 102 Top-1 misses, 67 retrieve another recording credited to
the same primary artist and 35 retrieve a different primary artist.
The accepted answer falls below the top five on 58 requests.
Fuzzy matching succeeds on 75 requests where MiniLM misses.

These are descriptive findings, not established causes. Same-artist
errors may involve different songs or versions. Primary-artist string
comparison is an approximate classification.

Requests share target recordings, so they are not independent samples.
Family grouping is heuristic; alias and translation completeness is
not guaranteed. Results describe this synthetic benchmark and should
not be generalized directly to real user traffic.

This is post-evaluation analysis. Frozen requests and gold remain
unchanged. RQ2 adaptation remains outstanding; training choices must
use training/dev inputs rather than these test results.
