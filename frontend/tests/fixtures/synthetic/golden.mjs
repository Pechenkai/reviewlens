import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import process from 'node:process'
import { fileURLToPath, URL } from 'node:url'
import { parse } from 'csv-parse/sync'
import { format, resolveConfig } from 'prettier'

const read = (file) => readFileSync(new URL(file, import.meta.url), 'utf8')

export function expectedReport() {
  const csv = parse(read('reviews.csv'), { columns: true })
  const { groups, reviews } = JSON.parse(read('annotations.json'))
  const evidenceByGroup = new Map(
    Object.keys(groups).map((id) => [id, new Set()]),
  )
  const ids = csv.map(({ id }) => id)
  assert.equal(new Set(ids).size, csv.length)
  assert.deepEqual(Object.keys(reviews).sort(), [...ids].sort())
  for (const { id, text } of csv) {
    for (const { group, evidence } of reviews[id]) {
      assert.ok(
        evidence && text.includes(evidence),
        `Invalid evidence for ${id}`,
      )
      assert.ok(evidenceByGroup.has(group), `Unknown group ${group} for ${id}`)
      evidenceByGroup.get(group).add(id)
    }
  }

  const total = csv.length
  const rated = (rows) =>
    rows
      .filter(({ rating }) => rating !== '')
      .map(({ rating }) => Number(rating))
  const average = (ratings) =>
    ratings.length ? ratings.reduce((a, b) => a + b, 0) / ratings.length : null
  const ratings = rated(csv)
  const issues = [...evidenceByGroup]
    .map(([group, ids]) => {
      const share = ids.size / total
      return {
        title: groups[group].title,
        review_ids: [...ids],
        review_count: ids.size,
        review_share: share,
        average_rating: average(rated(csv.filter(({ id }) => ids.has(id)))),
        priority: share >= 0.15 ? 'high' : share >= 0.05 ? 'medium' : 'low',
      }
    })
    .sort((a, b) => b.review_count - a.review_count)
  return {
    summary: {
      total_reviews: total,
      negative_reviews: ratings.length
        ? ratings.filter((rating) => rating <= 2).length
        : null,
      reviews_with_issues: new Set(
        issues.flatMap(({ review_ids }) => review_ids),
      ).size,
      average_rating: average(ratings),
      total_issues: issues.length,
    },
    issues,
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const result = expectedReport()
  if (process.argv.includes('--check')) {
    assert.deepEqual(JSON.parse(read('expected.json')), result)
  } else {
    const filepath = fileURLToPath(new URL('expected.json', import.meta.url))
    const config = await resolveConfig(filepath)
    writeFileSync(
      filepath,
      await format(JSON.stringify(result), { ...config, filepath }),
    )
  }
}
