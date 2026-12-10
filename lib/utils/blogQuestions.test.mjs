import test from 'node:test';
import assert from 'node:assert/strict';
import { extractBlogQuestions, slugifyQuestion, toPlainText, hasOwnPage, blogQuestionPath } from './blogQuestions.js';

const body = `Intro paragraph.

| No. | Question & Options | Answer |
| --- | --- | --- |
| 1 | What is the mass of 1.00 mol of water, H₂O?<br />A) 16 g<br />B) 18 g<br />C) 20 g<br />D) 34 g | **B) 18 g**<br />The molar mass is 2(1) + 16 = 18 g mol⁻¹, so 1.00 mol has a mass of 18 g. |
| 2 | Pick the [synonym](/mcqs) of **brave**.<br />A) Timid<br />B) Bold<br />C) Weak<br />D) Slow | **B) Bold**<br />Short. |
| 3 | What is the mass of 1.00 mol of water, H₂O?<br />A) 1<br />B) 2 | **A) 1**<br />A duplicate question in the same article must still get its own unique slug. |
| 4 | A row with no options at all | **A) Nothing** |
| 5 | Answer letter not among options?<br />A) x<br />B) y | **D) z**<br />This row cannot be trusted so it is skipped entirely from the output. |

| Topic | Notes |
| --- | --- |
| Not | an MCQ table |
`;

test('extracts question, options, answer and explanation from MCQ rows', () => {
  const [first] = extractBlogQuestions(body);
  assert.equal(first.number, '1');
  assert.equal(first.questionText, 'What is the mass of 1.00 mol of water, H₂O?');
  assert.deepEqual(first.options.map((o) => o.key), ['A', 'B', 'C', 'D']);
  assert.equal(first.answerKey, 'B');
  assert.equal(first.answerText, '18 g');
  assert.match(first.explanationText, /^The molar mass is/);
});

test('skips rows without options or with an answer that is not an option', () => {
  const numbers = extractBlogQuestions(body).map((q) => q.number);
  assert.deepEqual(numbers, ['1', '2', '3']);
});

test('gives duplicate questions unique slugs and keeps subscripts as digits', () => {
  const slugs = extractBlogQuestions(body).map((q) => q.slug);
  assert.equal(slugs[0], 'what-is-the-mass-of-1-00-mol-of-water-h2o');
  assert.equal(slugs[2], 'what-is-the-mass-of-1-00-mol-of-water-h2o-2');
  assert.equal(new Set(slugs).size, slugs.length);
});

test('plain text drops markdown links and bold markers', () => {
  assert.equal(toPlainText('Pick the [synonym](/mcqs) of **brave**.<br />Next'), 'Pick the synonym of brave. Next');
});

test('long slugs are cut at a word boundary', () => {
  const slug = slugifyQuestion('word '.repeat(40));
  assert.ok(slug.length <= 90);
  assert.ok(!slug.endsWith('-'));
  assert.ok(slug.split('-').every((part) => part === 'word'));
});

test('only questions with a real explanation get their own page', () => {
  const [first, second] = extractBlogQuestions(body);
  assert.equal(hasOwnPage(first), true);
  assert.equal(hasOwnPage(second), false);
});

test('builds the question URL under its article', () => {
  assert.equal(blogQuestionPath('nat-ie-stoichiometry', 'abc'), '/blog/nat-ie-stoichiometry/question/abc');
});
