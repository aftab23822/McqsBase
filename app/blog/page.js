import { cache } from 'react'
import { notFound } from 'next/navigation'
import Navbar from '../../src/components/Navbar'
import Blog from '../../src/components/Blog'
import Footer from '../../src/components/Footer'
import { ReCaptchaProvider } from '../../src/components/recaptcha'
import { generateSEOMetadata } from '../../src/components/SEO'
import { listPublishedBlogs } from '../../lib/services/blogService'
import { estimateReadTime } from '../../lib/utils/blogContent'
import { blogListHref, paginateBlogArticles, parsePageNumber } from '../../lib/utils/blogListing'
import { blogArticles } from '../../src/data/blogArticles'

export const dynamic = 'force-dynamic';

function categoryParam(value) {
  const text = Array.isArray(value) ? value[0] : value;
  return typeof text === 'string' ? text.slice(0, 80) : '';
}

// Shared by generateMetadata and the page within one request: one DB query.
const loadDynamicArticles = cache(async () => {
  try {
    const blogs = await listPublishedBlogs(500);
    return blogs.map((blog) => {
      const published = blog.publishedAt ? new Date(blog.publishedAt).toISOString() : '';
      return {
        title: blog.title,
        excerpt: blog.excerpt || blog.metaDescription,
        category: blog.category || 'Exam Guide',
        date: published ? published.slice(0, 10) : 'New',
        sortDate: published,
        readTime: estimateReadTime(blog.body),
        slug: blog.seoUri
      };
    });
  } catch (error) {
    console.error('Failed to load dynamic blog articles:', error);
    return [];
  }
});

async function loadListing(searchParams) {
  const params = (await searchParams) || {};
  const page = parsePageNumber(params.page);
  if (page === null) return null;

  const dynamicArticles = await loadDynamicArticles();
  const staticArticles = Object.entries(blogArticles).map(([slug, article]) => ({
    title: article.title,
    excerpt: article.excerpt,
    category: article.category || 'Exam Guide',
    date: article.date || '2026',
    readTime: article.readTime || estimateReadTime(article.body || ''),
    slug
  }));

  return paginateBlogArticles([...dynamicArticles, ...staticArticles], {
    page,
    category: categoryParam(params.category)
  });
}

export async function generateMetadata({ searchParams }) {
  const listing = await loadListing(searchParams);
  if (!listing) return { title: 'Page Not Found - McqsBase', robots: 'noindex' };

  const suffix = [listing.category, listing.page > 1 ? `Page ${listing.page}` : '']
    .filter(Boolean)
    .join(' - ');
  const metadata = generateSEOMetadata({
    title: `Exam Preparation Articles & Blog${suffix ? ` - ${suffix}` : ''} - McqsBase`,
    description: 'Read expert articles, preparation tips, and strategies for competitive exams in Pakistan. Learn effective techniques for FPSC, SPSC, PPSC, and NTS exam preparation.',
    keywords: 'exam preparation articles, competitive exam tips, study strategies pakistan, FPSC preparation, SPSC tips, PPSC exam preparation, NTS preparation articles, CSS preparation blog',
    url: blogListHref({ page: listing.page, category: listing.category })
  });

  // Category views repeat articles already listed in the main pages; let
  // crawlers follow their links without indexing them as separate pages.
  if (listing.category) metadata.robots = 'noindex, follow';
  return metadata;
}

export default async function BlogPage({ searchParams }) {
  const listing = await loadListing(searchParams);
  if (!listing) notFound();

  const recaptchaSiteKey = process.env.NEXT_PUBLIC_RECAPTCHA_SITE_KEY || 'your-recaptcha-site-key';

  return (
    <ReCaptchaProvider siteKey={recaptchaSiteKey}>
      <Navbar />
      <Blog listing={listing} />
      <Footer />
    </ReCaptchaProvider>
  )
}
