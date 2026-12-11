import { describe, expect, it } from 'vitest'

import { parseSuggestedChoice, suggestedApprovalChoice, suggestedField } from './approval-suggested'

describe('approval-suggested', () => {
  it('keeps once, session and always only', () => {
    expect(['once', 'session', 'always'].map(parseSuggestedChoice)).toEqual(['once', 'session', 'always'])

    for (const bad of ['deny', 'Once', '', 3, null, undefined, {}, ['once']]) {
      expect(parseSuggestedChoice(bad)).toBeUndefined()
    }
  })

  it('suggestedField is empty without a valid suggestion', () => {
    expect(suggestedField(undefined)).toEqual({})
    expect(suggestedField('deny')).toEqual({})
    expect(suggestedField('session')).toEqual({ suggested: 'session' })
  })

  it('suggestedApprovalChoice needs the choice to be offered', () => {
    expect(suggestedApprovalChoice({ suggested: 'always' }, ['once', 'always'])).toBe('always')
    expect(suggestedApprovalChoice({ suggested: 'always' }, ['once', 'session'])).toBeUndefined()
    expect(suggestedApprovalChoice({ suggested: 'deny' }, ['once', 'session', 'always'])).toBeUndefined()
    expect(suggestedApprovalChoice({}, ['once'])).toBeUndefined()
  })
})
