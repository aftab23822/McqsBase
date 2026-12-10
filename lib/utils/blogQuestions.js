// Extracts the MCQs embedded in a blog article body so each one can be served
// on its own page. A search for one exact question matches a page whose title
// and heading are that question far better than question 57 of a 99-item list.
//
// Daily articles store MCQs as markdown table rows:
//   | 12 | Question text<br />A) one<br />B) two | **B) two**<br />Why B is right. |
// Some older articles use a separate "Explanation" column instead.

import { parseBlogBody } from './blogContent.js';

const OPTION_PATTERN = /^([A-E])[.)]\s+/;
const BREAK_PATTERN = /<br\s*\/?>/i;

// Markdown links, bold markers and line breaks become plain text for titles,
// slugs and structured data. The page body still renders the original markup.
export function toPlainText(text = '') {
  return String(text)
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '$1')
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/<[^>]*>/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

// NFKD turns subscripts and superscripts into digits first, so "H₂O" becomes
// "h2o" rather than "ho".
export function slugifyQuestion(text, maxLength = 90) {
  let slug = toPlainText(text)
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9\s-]/g, ' ')
    .trim()
    .replace(/[\s-]+/g, '-');

  if (slug.length > maxLength) {
    slug = slug.slice(0, maxLength);
    // Cut at a word boundary so slugs do not end mid-word.
    const lastHyphen = slug.lastIndexOf('-');
    if (lastHyphen > maxLength * 0.6) slug = slug.slice(0, lastHyphen);
  }

  return slug.replace(/^-+|-+$/g, '') || 'question';
}

function isMcqTable(block) {
  const headers = block.headers.map((header) => header.toLowerCase());
  return (
    headers.some((header) => header.includes('question') && header.includes('option')) &&
    headers.some((header) => header.includes('answer'))
  );
}

function splitQuestionAndOptions(text = '') {
  const parts = text.split(BREAK_PATTERN).map((part) => part.trim()).filter(Boolean);
  const optionsStart = parts.findIndex((part) => OPTION_PATTERN.test(part));
  if (optionsStart === -1) return { question: text.trim(), options: [] };

  return {
    question: parts.slice(0, optionsStart).join(' '),
    options: parts.slice(optionsStart).map((option, index) => ({
      key: option.match(OPTION_PATTERN)?.[1] || String.fromCharCode(65 + index),
      text: option.replace(OPTION_PATTERN, '').trim()
    }))
  };
}

function splitAnswerAndExplanation(cell = '') {
  const [answer = '', ...rest] = cell.split(BREAK_PATTERN).map((part) => part.trim());
  return { answer, explanation: rest.filter(Boolean).join(' ') };
}

function answerKeyOf(answer = '') {
  return toPlainText(answer).match(/^([A-E])[.)]/)?.[1] || '';
}

/**
 * Returns every MCQ in the article body, in reading order, each with a slug that
 * is unique within the article. Rows without a question, options or a
 * recognisable answer are skipped: they would make thin, broken pages.
 */
export function extractBlogQuestions(body = '') {
  const questions = [];
  const usedSlugs = new Map();

  for (const block of parseBlogBody(body)) {
    if (block.type !== 'table' || !isMcqTable(block)) continue;
    const explanationColumn = block.headers.findIndex((header) => header.toLowerCase().includes('explanation'));

    for (const row of block.rows) {
      const { question, options } = splitQuestionAndOptions(row[1] || '');
      const split = splitAnswerAndExplanation(row[2] || '');
      const explanation = explanationColumn >= 0 ? (row[explanationColumn] || '').trim() : split.explanation;
      const answerKey = answerKeyOf(split.answer);
      const correct = options.find((option) => option.key === answerKey);
      if (!toPlainText(question) || options.length < 2 || !correct) continue;

      const baseSlug = slugifyQuestion(question);
      const seen = usedSlugs.get(baseSlug) || 0;
      usedSlugs.set(baseSlug, seen + 1);

      questions.push({
        number: String(row[0] || questions.length + 1).replace(/\D/g, '') || String(questions.length + 1),
        slug: seen ? `${baseSlug}-${seen + 1}` : baseSlug,
        question,
        questionText: toPlainText(question),
        options,
        answerKey,
        answerText: toPlainText(correct.text),
        explanation,
        explanationText: toPlainText(explanation)
      });
    }
  }

  return questions;
}

export function blogQuestionPath(articleSlug, questionSlug) {
  return `/blog/${encodeURIComponent(articleSlug)}/question/${encodeURIComponent(questionSlug)}`;
}

// Older articles list only the answer letter. A page holding nothing but a
// question and "B" is the thin content Google declines to index, so only
// questions with a real explanation get a page of their own; the rest stay in
// the article.
export const MIN_EXPLANATION_LENGTH = 40;

export function hasOwnPage(question) {
  return question.explanationText.length >= MIN_EXPLANATION_LENGTH;
}

// Article bodies are immutable once published, so parsing each one once per
// server instance is enough. Keyed by slug + body length to survive edits.
const cache = new Map();

export function getBlogQuestions(articleSlug, body = '') {
  const key = `${articleSlug}:${body.length}`;
  if (!cache.has(key)) cache.set(key, extractBlogQuestions(body));
  return cache.get(key);
}

export function getBlogQuestionPages(articleSlug, body = '') {
  return getBlogQuestions(articleSlug, body).filter(hasOwnPage);
}
