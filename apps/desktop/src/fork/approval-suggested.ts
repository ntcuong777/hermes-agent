/** fork: the suggested approval choice (`ApprovalRequestParams.suggested`, `approval/suggested.py`).
 *  A plugin may name once, session or always; the card highlights it and never answers it. The reader
 *  and the offered-check live here (fork-owned); upstream's files carry one line each. With the fork
 *  card absent the field is simply unused. */

export type ApprovalSuggestedChoice = 'once' | 'session' | 'always'

const SUGGESTED_CHOICES: readonly ApprovalSuggestedChoice[] = ['once', 'session', 'always']

/** The suggested choice a payload carries, or undefined. `deny`, unknown words, null and other types are dropped. */
export const parseSuggestedChoice = (value: unknown): ApprovalSuggestedChoice | undefined =>
  SUGGESTED_CHOICES.find(choice => choice === value)

/** Spread into a parked request: nothing at all when the payload has no valid suggestion. */
export const suggestedField = (value: unknown): { suggested?: ApprovalSuggestedChoice } => {
  const suggested = parseSuggestedChoice(value)

  return suggested ? { suggested } : {}
}

/** The suggestion a card may show: valid AND among the choices this card really offers, else undefined. */
export const suggestedApprovalChoice = (
  request: { suggested?: unknown },
  offered: readonly ApprovalSuggestedChoice[]
): ApprovalSuggestedChoice | undefined => {
  const suggested = parseSuggestedChoice(request.suggested)

  return suggested && offered.includes(suggested) ? suggested : undefined
}
