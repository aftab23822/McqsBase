// Server-side listing for /blog: newest first, optional category filter, and
// numbered pages reachable through plain links (?page=2) that crawlers follow.

export const BLOG_PAGE_SIZE = 12;

function sortKey(article) {
  const value = article.sortDate || article.date;
  if (typeof value !== 'string') return '';
  if (/^\d{4}-\d{2}-\d{2}/.test(value)) return value.slice(0, 10);
  if (/^\d{4}$/.test(value)) return `${value}-01-01`;
  return '';
}

export function parsePageNumber(value) {
  if (value === undefined || value === null || value === '') return 1;
  const text = Array.isArray(value) ? value[0] : String(value);
  return /^[1-9]\d{0,4}$/.test(text) ? Number(text) : null;
}

/**
 * articles: [{ slug, title, category, date, sortDate?, ... }]
 * Returns null when the requested page does not exist, so the route can 404
 * instead of serving an empty, indexable page.
 */
export function paginateBlogArticles(articles, { page = 1, category = '', pageSize = BLOG_PAGE_SIZE } = {}) {
  const seen = new Set();
  const unique = articles.filter((article) => {
    if (!article?.slug || seen.has(article.slug)) return false;
    seen.add(article.slug);
    return true;
  });

  const sorted = unique
    .map((article, index) => ({ article, index, key: sortKey(article) }))
    .sort((a, b) => b.key.localeCompare(a.key) || a.index - b.index)
    .map(({ article }) => article);

  const counts = new Map();
  for (const article of sorted) {
    const name = article.category || 'Exam Guide';
    counts.set(name, (counts.get(name) || 0) + 1);
  }
  const categories = [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([name, count]) => ({ name, count }));

  const activeCategory = category && counts.has(category) ? category : '';
  if (category && !activeCategory) return null;

  const filtered = activeCategory
    ? sorted.filter((article) => (article.category || 'Exam Guide') === activeCategory)
    : sorted;
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  if (!Number.isInteger(page) || page < 1 || page > totalPages) return null;

  return {
    articles: filtered.slice((page - 1) * pageSize, page * pageSize),
    featured: sorted.slice(0, 3),
    categories,
    category: activeCategory,
    page,
    totalPages,
    total: filtered.length
  };
}

export function blogListHref({ page = 1, category = '' } = {}) {
  const params = new URLSearchParams();
  if (category) params.set('category', category);
  if (page > 1) params.set('page', String(page));
  const query = params.toString();
  return query ? `/blog?${query}` : '/blog';
}

// Compact page list: 1 … 4 5 [6] 7 8 … 20
export function pageWindow(page, totalPages, radius = 2) {
  const pages = new Set([1, totalPages]);
  for (let p = page - radius; p <= page + radius; p += 1) {
    if (p >= 1 && p <= totalPages) pages.add(p);
  }
  const sorted = [...pages].sort((a, b) => a - b);
  const result = [];
  sorted.forEach((p, i) => {
    if (i > 0 && p - sorted[i - 1] > 1) result.push('gap');
    result.push(p);
  });
  return result;
}
