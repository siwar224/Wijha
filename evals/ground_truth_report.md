# Ground truth evaluation: @cf/baai/bge-m3

Run on 2027-01-01. Ground truth file: b383ea14. Questions are shown by ID only.

## Questions with an answer in the chunks

| Questions | Hit@1 | Hit@3 | MRR |
| --- | --- | --- | --- |
| All | 83% (35 of 42) | 98% (41 of 42) | 0.90 |
| ar | 88% (7 of 8) | 100% (8 of 8) | 0.94 |
| en | 84% (16 of 19) | 100% (19 of 19) | 0.91 |
| fr | 80% (12 of 15) | 93% (14 of 15) | 0.87 |
| Same 3 chunks for everybody | 24% (10 of 42) | 64% (27 of 42) |  |

The real Hit@1 is probably between 69% and 92%, and the real Hit@3 between 88% and 100%.

## Is every needed fact in the first 3 chunks?

| Questions | Complete |
| --- | --- |
| All | 98% (41 of 42) |
| With several facts | 100% (18 of 18) |
| That need several chunks | 100% (3 of 3) |

## Mistakes: the right chunk is not first, or a fact is missing

| Question | Language | Position | Facts found | Right | First 3 |
| --- | --- | --- | --- | --- | --- |
| GT-14 | en | 2 | 1 of 1 | tourism 2, tourism 4 | tourism 1 (0.624), tourism 2 (0.576), contacts 4 (0.558) |
| GT-18 | fr | 2 | 1 of 1 | tourism 2, tourism 4 | tourism 3 (0.585), tourism 4 (0.576), cost 4 (0.527) |
| GT-28 | en | 2 | 11 of 11 | tourism 2, tourism 4 | tourism 1 (0.697), tourism 2 (0.647), cost 2 (0.549) |
| GT-32 | fr | 2 | 2 of 2 | photo 1 | tourism 3 (0.574), photo 1 (0.552), tourism 4 (0.519) |
| GT-35 | fr | 4 | 0 of 1 | photo 4 | photo 2 (0.532), tourism 3 (0.524), photo 1 (0.523) |
| GT-36 | en | 3 | 1 of 1 | photo 4 | photo 1 (0.541), photo 3 (0.501), photo 4 (0.490) |
| GT-40 | ar | 2 | 2 of 2 | photo 1 | tourism 1 (0.502), photo 1 (0.490), photo 2 (0.481) |

## Before and after

Only the 40 questions that both versions can answer.

| Version | Hit@1 | Hit@3 | MRR |
| --- | --- | --- | --- |
| 33 chunks | 78% (31 of 40) | 95% (38 of 40) | 0.85 |
| 17 chunks | 82% (33 of 40) | 98% (39 of 40) | 0.90 |

| Question | Position before | Position after |
| --- | --- | --- |
| GT-18 | 3 | 2 |
| GT-27 | 5 | 1 |
| GT-32 | 3 | 2 |
| GT-33 | 2 | 1 |
| GT-35 | 10 | 4 |
| GT-40 | 3 | 2 |

## In the documents, but lost before the search

| Question | Language | First 3 |
| --- | --- | --- |

## No answer in the documents

| Question | Language | First 3 |
| --- | --- | --- |
| GT-43 | en | tourism 1 (0.612), contacts 4 (0.562), tourism 2 (0.548) |
| GT-44 | fr | tourism 3 (0.537), cost 4 (0.534), tourism 4 (0.526) |
| GT-45 | ar | tourism 3 (0.620), contacts 4 (0.557), tourism 4 (0.542) |
| GT-46 | fr | cost 4 (0.592), cost 3 (0.586), tourism 4 (0.536) |
| GT-47 | en | tourism 2 (0.564), tourism 1 (0.563), cost 2 (0.532) |
| GT-48 | ar | tourism 3 (0.620), tourism 2 (0.605), cost 2 (0.495) |
| GT-49 | en | contacts 3 (0.734), cost 1 (0.632), contacts 1 (0.583) |
| GT-50 | fr | tourism 4 (0.677), tourism 3 (0.627), cost 3 (0.531) |
