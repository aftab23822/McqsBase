import Link from 'next/link';
import { notFound } from 'next/navigation';
import Navbar from '../../../../../src/components/Navbar';
import Footer from '../../../../../src/components/Footer';
import { ReCaptchaProvider } from '../../../../../src/components/recaptcha';
import { DEFAULT_BASE_URL, generateSEOMetadata } from '../../../../../src/components/SEO';
import { blogArticles } from '../../../../../src/data/blogArticles';
import { blogQuestionPath, getBlogQuestionPages } from '../../../../../lib/utils/blogQuestions';

// Article files never change after publishing, so each question page is
// rendered once on first request and then served from the CDN. That keeps
// thousands of pages from costing a function call on every visit.
export const revalidate = 604800;
export const dynamicParams = true;

export function generateStaticParams() {
  return [];
}

function truncate(text, max) {
  if (text.length <= max) return text;
  const cut = text.slice(0, max - 1);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(' '), max * 0.6))}…`;
}

async function loadQuestion(params) {
  const { slug, question: questionSlug } = await params;
  const article = blogArticles[slug];
  if (!article?.body) return null;

  const questions = getBlogQuestionPages(slug, article.body);
  const index = questions.findIndex((item) => item.slug === questionSlug);
  if (index === -1) return null;

  return { slug, article, questions, index, question: questions[index] };
}

export async function generateMetadata({ params }) {
  const data = await loadQuestion(params);
  if (!data) return { title: 'Question Not Found - McqsBase', robots: 'noindex' };

  const { slug, question } = data;
  return generateSEOMetadata({
    title: `${truncate(question.questionText, 70)} - MCQ Answer | McqsBase`,
    description: truncate(
      `Answer: ${question.answerKey}) ${question.answerText}. ${question.explanationText}`,
      158
    ),
    url: blogQuestionPath(slug, question.slug)
  });
}

export default async function BlogQuestionPage({ params }) {
  const data = await loadQuestion(params);
  if (!data) notFound();

  const { slug, article, questions, index, question } = data;
  const pageUrl = `${DEFAULT_BASE_URL}${blogQuestionPath(slug, question.slug)}`;
  const articleUrl = `${DEFAULT_BASE_URL}/blog/${slug}`;
  const previous = questions[index - 1];
  const next = questions[index + 1];
  // Neighbouring questions from the same set, so readers and crawlers can move
  // through the set without returning to the long article.
  const nearby = questions
    .slice(Math.max(0, index - 3), index + 4)
    .filter((item) => item.slug !== question.slug)
    .slice(0, 6);
  const recaptchaSiteKey = process.env.NEXT_PUBLIC_RECAPTCHA_SITE_KEY || 'your-recaptcha-site-key';

  const structuredData = [
    {
      '@context': 'https://schema.org',
      '@type': 'Quiz',
      name: question.questionText,
      url: pageUrl,
      about: article.category || undefined,
      educationalLevel: 'Competitive exam preparation',
      isPartOf: { '@type': 'CreativeWork', name: article.title, url: articleUrl },
      hasPart: {
        '@type': 'Question',
        eduQuestionType: 'Multiple choice',
        learningResourceType: 'Practice problem',
        text: question.questionText,
        suggestedAnswer: question.options
          .filter((option) => option.key !== question.answerKey)
          .map((option) => ({ '@type': 'Answer', text: option.text })),
        acceptedAnswer: {
          '@type': 'Answer',
          text: question.answerText,
          answerExplanation: { '@type': 'Comment', text: question.explanationText }
        }
      }
    },
    {
      '@context': 'https://schema.org',
      '@type': 'BreadcrumbList',
      itemListElement: [
        { '@type': 'ListItem', position: 1, name: 'Home', item: `${DEFAULT_BASE_URL}/` },
        { '@type': 'ListItem', position: 2, name: 'Blog', item: `${DEFAULT_BASE_URL}/blog` },
        { '@type': 'ListItem', position: 3, name: article.title, item: articleUrl },
        { '@type': 'ListItem', position: 4, name: `Question ${question.number}`, item: pageUrl }
      ]
    }
  ];

  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(structuredData) }} />
      <ReCaptchaProvider siteKey={recaptchaSiteKey}>
        <Navbar />
        <main className="min-h-screen bg-gradient-to-br from-gray-50 to-white py-10">
          <div className="mx-auto max-w-3xl px-4">
            <nav aria-label="Breadcrumb" className="mb-6 text-sm text-gray-500">
              <ol className="flex flex-wrap items-center gap-1">
                <li><Link href="/" className="hover:text-blue-700">Home</Link> ›</li>
                <li><Link href="/blog" className="hover:text-blue-700">Blog</Link> ›</li>
                <li><Link href={`/blog/${slug}`} className="hover:text-blue-700">{truncate(article.title, 60)}</Link> ›</li>
                <li aria-current="page" className="text-gray-700">Question {question.number}</li>
              </ol>
            </nav>

            <article className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
              <header className="border-b border-slate-200 bg-slate-50 px-6 py-4">
                <p className="text-sm font-semibold uppercase tracking-wide text-emerald-700">
                  {article.category || 'MCQ Practice'} · Question {question.number} of {questions.length}
                </p>
              </header>

              <div className="px-6 py-6">
                <h1 className="mb-6 text-2xl font-bold leading-snug text-slate-900">{question.questionText}</h1>

                <ol className="grid gap-3" aria-label="Options">
                  {question.options.map((option) => {
                    const correct = option.key === question.answerKey;
                    return (
                      <li
                        key={option.key}
                        className={`flex gap-3 rounded-md border px-4 py-3 text-base ${
                          correct ? 'border-emerald-300 bg-emerald-50 font-bold text-emerald-800' : 'border-slate-200 bg-slate-50 text-slate-700'
                        }`}
                      >
                        <span className="font-bold">{option.key}.</span>
                        <span>{option.text}</span>
                      </li>
                    );
                  })}
                </ol>

                <section className="mt-6 rounded-md bg-amber-50 px-4 py-3" aria-labelledby="answer-heading">
                  <h2 id="answer-heading" className="text-sm font-bold uppercase text-emerald-700">Correct answer</h2>
                  <p className="mt-1 text-lg font-semibold text-slate-900">
                    {question.answerKey}) {question.answerText}
                  </p>
                </section>

                <section className="mt-4 rounded-md border-l-4 border-slate-800 bg-white px-4 py-3" aria-labelledby="explanation-heading">
                  <h2 id="explanation-heading" className="text-sm font-bold uppercase text-slate-800">Explanation</h2>
                  <p className="mt-1 text-base leading-relaxed text-slate-600">{question.explanationText}</p>
                </section>
              </div>

              <footer className="flex items-center justify-between gap-4 border-t border-slate-200 px-6 py-4 text-sm font-semibold">
                {previous ? (
                  <Link href={blogQuestionPath(slug, previous.slug)} className="text-blue-700 hover:underline">
                    ← Previous question
                  </Link>
                ) : <span />}
                {next ? (
                  <Link href={blogQuestionPath(slug, next.slug)} className="text-blue-700 hover:underline">
                    Next question →
                  </Link>
                ) : <span />}
              </footer>
            </article>

            <p className="mt-6 text-base text-slate-700">
              This question is part of{' '}
              <Link href={`/blog/${slug}#q${question.number}`} className="font-semibold text-blue-700 underline underline-offset-4">
                {article.title}
              </Link>
              . Practise the full set to test yourself under exam conditions.
            </p>

            {nearby.length > 0 && (
              <section className="mt-8" aria-labelledby="more-heading">
                <h2 id="more-heading" className="mb-3 text-lg font-bold text-slate-900">More questions from this set</h2>
                <ul className="space-y-2">
                  {nearby.map((item) => (
                    <li key={item.slug}>
                      <Link href={blogQuestionPath(slug, item.slug)} className="text-blue-700 hover:underline">
                        Q{item.number}. {truncate(item.questionText, 110)}
                      </Link>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        </main>
        <Footer />
      </ReCaptchaProvider>
    </>
  );
}
