export type ApprovalSuggestedChoice = 'always' | 'once' | 'session'

const SUGGESTABLE: readonly ApprovalSuggestedChoice[] = ['once', 'session', 'always']

/**
 * The suggested approval choice a gateway frame carries, or undefined. Only once, session and always count;
 * `deny`, unknown words, null and other types are dropped, so the card stays as it is without the field.
 * The prompt re-checks the value against the choices it really offers (`approvalSuggested`).
 */
export const suggestedChoice = (value: unknown): ApprovalSuggestedChoice | undefined =>
  SUGGESTABLE.find(choice => choice === value)

/** Spread into an approval request: nothing at all when there is no valid suggestion. */
export const suggestedField = (value: unknown): { suggested?: ApprovalSuggestedChoice } => {
  const suggested = suggestedChoice(value)

  return suggested ? { suggested } : {}
}
