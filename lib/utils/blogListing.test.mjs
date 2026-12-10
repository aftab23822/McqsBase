import test from 'node:test';
import assert from 'node:assert/strict';
import { paginateBlogArticles, parsePageNumber, blogListHref, pageWindow } from './blogListing.js';

const articles = Array.from({ length: 30 }, (_, i) => ({
  slug: `a${i}`,
  title: `Article ${i}`,
  category: i % 3 === 0 ? 'Exam Guide' : 'Subject Guide',
  date: `2026-11-${String(i + 1).padStart(2, '0')}`
}));

test('sorts newest first and slices pages', () => {
  const first = paginateBlogArticles(articles, { page: 1, pageSize: 12 });
  assert.equal(first.totalPages, 3);
  assert.equal(first.articles[0].slug, 'a29');
  assert.equal(first.articles.length, 12);
  const last = paginateBlogArticles(articles, { page: 3, pageSize: 12 });
  assert.equal(last.articles.length, 6);
  assert.equal(last.articles.at(-1).slug, 'a0');
});

test('year-only and missing dates sort after dated articles', () => {
  const result = paginateBlogArticles([
    { slug: 'old', title: 'Old', date: '2026' },
    { slug: 'new', title: 'New', date: '2026-12-09' },
    { slug: 'none', title: 'None' }
  ]);
  assert.deepEqual(result.articles.map((a) => a.slug), ['new', 'old', 'none']);
});

test('filters by category and counts categories', () => {
  const result = paginateBlogArticles(articles, { category: 'Exam Guide', pageSize: 12 });
  assert.equal(result.total, 10);
  assert.ok(result.articles.every((a) => a.category === 'Exam Guide'));
  assert.deepEqual(result.categories.map((c) => c.name), ['Subject Guide', 'Exam Guide']);
});

test('returns null for pages or categories that do not exist', () => {
  assert.equal(paginateBlogArticles(articles, { page: 4, pageSize: 12 }), null);
  assert.equal(paginateBlogArticles(articles, { category: 'Nope' }), null);
});

test('drops duplicate slugs, keeping the first', () => {
  const result = paginateBlogArticles([{ slug: 'x', title: 'DB', date: '2026-01-02' }, { slug: 'x', title: 'Static', date: '2026-01-01' }]);
  assert.equal(result.total, 1);
  assert.equal(result.articles[0].title, 'DB');
});

test('parses page numbers strictly', () => {
  assert.equal(parsePageNumber(undefined), 1);
  assert.equal(parsePageNumber('3'), 3);
  assert.equal(parsePageNumber('0'), null);
  assert.equal(parsePageNumber('2abc'), null);
  assert.equal(parsePageNumber(['5']), 5);
});

test('builds list links without a page parameter for page 1', () => {
  assert.equal(blogListHref({ page: 1 }), '/blog');
  assert.equal(blogListHref({ page: 2 }), '/blog?page=2');
  assert.equal(blogListHref({ page: 2, category: 'Exam Guide' }), '/blog?category=Exam+Guide&page=2');
});

test('page window keeps first, last and neighbours', () => {
  assert.deepEqual(pageWindow(6, 20), [1, 'gap', 4, 5, 6, 7, 8, 'gap', 20]);
  assert.deepEqual(pageWindow(1, 3), [1, 2, 3]);
});
