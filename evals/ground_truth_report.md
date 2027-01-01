# Ground truth evaluation: @cf/baai/bge-m3

Run on 2027-01-01. Ground truth file: 57485521. Questions are shown by ID only.

## Questions with an answer in the chunks

| Questions | Hit@1 | Hit@3 | MRR |
| --- | --- | --- | --- |
| All | 78% (31 of 40) | 95% (38 of 40) | 0.85 |
| ar | 75% (6 of 8) | 100% (8 of 8) | 0.85 |
| en | 83% (15 of 18) | 100% (18 of 18) | 0.91 |
| fr | 71% (10 of 14) | 86% (12 of 14) | 0.76 |
| Same 3 chunks for everybody | 25% (10 of 40) | 68% (27 of 40) |  |

The real Hit@1 is probably between 62% and 88%, and the real Hit@3 between 83% and 99%.

## Is every needed fact in the first 3 chunks?

| Questions | Complete |
| --- | --- |
| All | 92% (37 of 40) |
| With several facts | 94% (17 of 18) |
| That need several chunks | 67% (2 of 3) |

## Mistakes: the right chunk is not first, or a fact is missing

| Question | Language | Position | Facts found | Right | First 3 |
| --- | --- | --- | --- | --- | --- |
| GT-14 | en | 2 | 1 of 1 | tourism 2, tourism 4, tourism 14, tourism 16 | tourism 1 (0.624), tourism 2 (0.576), tourism 6 (0.552) |
| GT-18 | fr | 3 | 1 of 1 | tourism 2, tourism 7, tourism 14, tourism 19 | tourism 18 (0.607), tourism 13 (0.585), tourism 19 (0.581) |
| GT-27 | fr | 5 | 0 of 1 | tourism 2, tourism 14 | tourism 20 (0.532), tourism 17 (0.531), tourism 19 (0.522) |
| GT-28 | en | 2 | 11 of 11 | tourism 2, tourism 3, tourism 4, tourism 5, tourism 6, tourism 7, tourism 8, tourism 9, tourism 10, tourism 11, tourism 12, tourism 14, tourism 15, tourism 16, tourism 17, tourism 18, tourism 19, tourism 20, tourism 21, tourism 22, tourism 23, tourism 24 | tourism 1 (0.698), tourism 6 (0.675), tourism 2 (0.647) |
| GT-32 | fr | 3 | 2 of 2 | photo 1 | tourism 13 (0.574), tourism 18 (0.565), photo 1 (0.552) |
| GT-33 | ar | 2 | 1 of 1 | photo 3 | tourism 5 (0.517), photo 3 (0.510), tourism 14 (0.502) |
| GT-35 | fr | 10 | 0 of 1 | photo 4 | tourism 17 (0.581), tourism 24 (0.545), tourism 20 (0.544) |
| GT-36 | en | 3 | 1 of 1 | photo 4 | photo 1 (0.541), photo 3 (0.501), photo 4 (0.490) |
| GT-39 | en | 1 | 4 of 5 | photo 1, photo 2, photo 3 | photo 3 (0.594), photo 2 (0.588), tourism 5 (0.581) |
| GT-40 | ar | 3 | 2 of 2 | photo 1 | tourism 5 (0.506), tourism 1 (0.502), photo 1 (0.490) |

## In the documents, but lost before the search

| Question | Language | First 3 |
| --- | --- | --- |
| GT-12 | en | cost 2 (0.627), tourism 2 (0.560), tourism 4 (0.499) |
| GT-13 | fr | cost 2 (0.563), tourism 14 (0.527), tourism 16 (0.449) |

## No answer in the documents

| Question | Language | First 3 |
| --- | --- | --- |
| GT-43 | en | tourism 1 (0.612), tourism 6 (0.588), tourism 2 (0.548) |
| GT-44 | fr | tourism 22 (0.558), tourism 18 (0.552), tourism 13 (0.537) |
| GT-45 | ar | tourism 13 (0.619), tourism 18 (0.552), tourism 14 (0.541) |
| GT-46 | fr | cost 4 (0.592), tourism 22 (0.590), cost 3 (0.586) |
| GT-47 | en | tourism 5 (0.598), tourism 8 (0.578), tourism 7 (0.576) |
| GT-48 | ar | tourism 18 (0.647), tourism 13 (0.620), tourism 2 (0.605) |
| GT-49 | en | cost 1 (0.632), cost 2 (0.531), tourism 4 (0.527) |
| GT-50 | fr | tourism 14 (0.678), tourism 23 (0.633), tourism 13 (0.627) |
