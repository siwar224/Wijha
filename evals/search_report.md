# Search evaluation: @cf/baai/bge-m3

22 questions have an answer in the chunks, 8 have none. The labels were written by Claude.

| Questions | Hit@1 | Hit@3 | MRR |
| --- | --- | --- | --- |
| All | 82% (18 of 22) | 100% (22 of 22) | 0.89 |
| ar | 75% (6 of 8) | 100% (8 of 8) | 0.83 |
| en | 88% (7 of 8) | 100% (8 of 8) | 0.94 |
| fr | 83% (5 of 6) | 100% (6 of 6) | 0.92 |
| Without the debatable labels | 85% (11 of 13) | 100% (13 of 13) | 0.91 |
| Accepting the debatable chunks too | 87% (20 of 23) | 100% (23 of 23) | 0.92 |
| Same 3 chunks for everybody | 32% (7 of 22) | 77% (17 of 22) | |

With only 22 questions, the real Hit@1 is probably between 61% and 93%, and the real Hit@3 between 85% and 100%.

## Mistakes: the right chunk is not first

| Question | Right | Position | Top 3 | Debatable |
| --- | --- | --- | --- | --- |
| q01 slt il me faut quoi comme papiers pour le visa italie ? | tourism 2, tourism 14 | 2 | tourism 18 (0.710), tourism 14 (0.648), tourism 13 (0.636) |  |
| q14 what size should the visa photo be | photo 1 | 2 | tourism 5 (0.614), photo 1 (0.610), tourism 10 (0.545) | yes |
| q20 وين ندفع فلوس الفيزا، في البنك ولا كي نحط الملف؟ | cost 1, cost 3 | 3 | cost 2 (0.483), tourism 12 (0.464), cost 1 (0.464) | yes |
| q22 انا محجبة، لازم ننحي الحجاب في التصويرة؟ | photo 3 | 3 | photo 2 (0.572), photo 1 (0.558), photo 3 (0.558) |  |

## Best scores

| Score | Question | Group | First chunk |
| --- | --- | --- | --- |
| 0.710 | q01 | wrong chunk first | tourism 18 |
| 0.702 | q09 | right chunk first | tourism 10 |
| 0.701 | q13 | right chunk first | cost 1 |
| 0.657 | q12 | right chunk first | cost 1 |
| 0.650 | q23 | right chunk first | tourism 5 |
| 0.642 | q04 | right chunk first | cost 3 |
| 0.614 | q07 | right chunk first | photo 3 |
| 0.614 | q14 | wrong chunk first | tourism 5 |
| 0.605 | q06 | visa, but no answer | tourism 22 |
| 0.598 | q27 | off-topic | tourism 4 |
| 0.595 | q08 | right chunk first | photo 1 |
| 0.593 | q10 | right chunk first | tourism 4 |
| 0.581 | q21 | right chunk first | cost 1 |
| 0.580 | q15 | right chunk first | photo 1 |
| 0.577 | q11 | right chunk first | tourism 12 |
| 0.576 | q17 | right chunk first | tourism 19 |
| 0.572 | q22 | wrong chunk first | photo 2 |
| 0.524 | q19 | right chunk first | cost 1 |
| 0.520 | q18 | right chunk first | tourism 1 |
| 0.511 | q30 | off-topic | cost 2 |
| 0.508 | q03 | right chunk first | tourism 20 |
| 0.489 | q02 | visa, but no answer | tourism 23 |
| 0.487 | q16 | right chunk first | photo 2 |
| 0.483 | q20 | wrong chunk first | cost 2 |
| 0.462 | q24 | right chunk first | photo 4 |
| 0.425 | q05 | right chunk first | cost 3 |
| 0.417 | q29 | off-topic | cost 2 |
| 0.382 | q26 | off-topic | cost 4 |
| 0.352 | q25 | off-topic | tourism 18 |
| 0.350 | q28 | off-topic | tourism 1 |
