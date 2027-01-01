# Search evaluation: @cf/baai/bge-m3

22 questions have an answer in the chunks, 8 have none. The labels were written by Claude.

| Questions | Hit@1 | Hit@3 | MRR |
| --- | --- | --- | --- |
| All | 73% (16 of 22) | 100% (22 of 22) | 0.85 |
| ar | 62% (5 of 8) | 100% (8 of 8) | 0.79 |
| en | 75% (6 of 8) | 100% (8 of 8) | 0.88 |
| fr | 83% (5 of 6) | 100% (6 of 6) | 0.89 |
| Without the debatable labels | 69% (9 of 13) | 100% (13 of 13) | 0.83 |
| Accepting the debatable chunks too | 78% (18 of 23) | 100% (23 of 23) | 0.88 |
| Same 3 chunks for everybody | 32% (7 of 22) | 77% (17 of 22) | |

With only 22 questions, the real Hit@1 is probably between 52% and 87%, and the real Hit@3 between 85% and 100%.

## Mistakes: the right chunk is not first

| Question | Right | Position | Top 3 | Debatable |
| --- | --- | --- | --- | --- |
| q03 ma soeur habite a milan et je vais dormir chez elle, faut quand meme une reservation d'hotel ? | tourism 2, tourism 4 | 3 | tourism 3 (0.493), cost 4 (0.460), tourism 4 (0.451) | yes |
| q09 do i need travel insurance for the visa and how much shoud it cover | tourism 2, tourism 4 | 2 | cost 1 (0.596), tourism 2 (0.569), cost 2 (0.559) |  |
| q10 how long does my passport have to be valid after the trip? | tourism 2, tourism 4 | 2 | tourism 1 (0.555), tourism 2 (0.551), cost 1 (0.481) |  |
| q17 لازم نحجز تذكرة الطيارة قبل ما نقدم على الفيزا؟ | tourism 2, tourism 4 | 2 | tourism 1 (0.531), tourism 2 (0.519), cost 2 (0.500) |  |
| q20 وين ندفع فلوس الفيزا، في البنك ولا كي نحط الملف؟ | cost 1, cost 3 | 2 | cost 2 (0.483), cost 1 (0.464), tourism 2 (0.405) | yes |
| q22 انا محجبة، لازم ننحي الحجاب في التصويرة؟ | photo 3 | 3 | photo 2 (0.572), photo 1 (0.558), photo 3 (0.558) |  |

## Best scores

| Score | Question | Group | First chunk |
| --- | --- | --- | --- |
| 0.701 | q13 | right chunk first | cost 1 |
| 0.657 | q12 | right chunk first | cost 1 |
| 0.648 | q01 | right chunk first | tourism 4 |
| 0.642 | q04 | right chunk first | cost 3 |
| 0.614 | q07 | right chunk first | photo 3 |
| 0.610 | q14 | right chunk first | photo 1 |
| 0.596 | q09 | wrong chunk first | cost 1 |
| 0.595 | q08 | right chunk first | photo 1 |
| 0.594 | q27 | off-topic | tourism 2 |
| 0.589 | q06 | visa, but no answer | cost 3 |
| 0.582 | q23 | right chunk first | tourism 2 |
| 0.581 | q21 | right chunk first | cost 1 |
| 0.580 | q15 | right chunk first | photo 1 |
| 0.572 | q22 | wrong chunk first | photo 2 |
| 0.555 | q10 | wrong chunk first | tourism 1 |
| 0.531 | q17 | wrong chunk first | tourism 1 |
| 0.524 | q19 | right chunk first | cost 1 |
| 0.520 | q18 | right chunk first | tourism 1 |
| 0.511 | q30 | off-topic | cost 2 |
| 0.493 | q03 | wrong chunk first | tourism 3 |
| 0.487 | q16 | right chunk first | photo 2 |
| 0.483 | q20 | wrong chunk first | cost 2 |
| 0.482 | q02 | visa, but no answer | tourism 4 |
| 0.462 | q24 | right chunk first | photo 4 |
| 0.425 | q05 | right chunk first | cost 3 |
| 0.417 | q29 | off-topic | cost 2 |
| 0.397 | q11 | right chunk first | tourism 2 |
| 0.382 | q26 | off-topic | cost 4 |
| 0.350 | q28 | off-topic | tourism 1 |
| 0.343 | q25 | off-topic | tourism 3 |
