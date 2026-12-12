import { expect, it } from 'vitest'
import { expectedReport } from './fixtures/synthetic/golden.mjs'
import expected from './fixtures/synthetic/expected.json'

it('matches the annotated synthetic CSV to the committed expected report', () => {
  expect(expectedReport()).toEqual(expected)
})
