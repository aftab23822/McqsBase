import { NextResponse } from 'next/server';
import { blogArticles } from '../../src/data/blogArticles';
import { blogQuestionPath, getBlogQuestionPages } from '../../lib/utils/blogQuestions';
import { SITE_URL, escapeXml } from '../../lib/utils/siteUrl';

// One page per blog MCQ that has an explanation. Built from the published
// article files, so it updates by itself whenever a daily article ships.
export const dynamic = 'force-dynamic';

function lastmodFor(article) {
  const value = article?.updatedDate || article?.date;
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : undefined;
}

export async function GET() {
  const urls = [];
  for (const [slug, article] of Object.entries(blogArticles)) {
    if (!article?.body) continue;
    const lastmod = lastmodFor(article);
    for (const question of getBlogQuestionPages(slug, article.body)) {
      urls.push(
        '<url><loc>' + escapeXml(SITE_URL + blogQuestionPath(slug, question.slug)) + '</loc>' +
        (lastmod ? '<lastmod>' + lastmod + '</lastmod>' : '') + '</url>'
      );
    }
  }

  const xml = '<?xml version="1.0" encoding="UTF-8"?>\n' +
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + urls.join('') + '</urlset>';

  return new NextResponse(xml, {
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, s-maxage=3600, stale-while-revalidate=86400'
    }
  });
}
