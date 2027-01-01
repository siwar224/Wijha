// The words for the results of the evaluation, shared by its two pages.
import { badge } from "./common.js";

export const MISSING = ["Answer correctness", "Faithfulness to the context", "Answer completeness", "Hallucination detection"];

export function verdictBadge({ verdict, position }) {
  if (verdict === "first") return badge("good", "Right chunk first");
  if (verdict === "in_top") return badge("warning", `Right chunk in position ${position}`);
  if (verdict === "missed") return badge("bad", "Right chunk missed");
  if (verdict === "no_answer") return badge("", "No answer in the documents");
  return badge("", "Not run");
}
