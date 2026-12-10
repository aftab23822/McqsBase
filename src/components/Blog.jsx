import React from 'react';
import Link from 'next/link';
import {
  BookOpen,
  Calendar,
  ArrowRight,
  Clock,
  FileText,
  ChevronLeft,
  ChevronRight
} from 'lucide-react';
import { blogListHref, pageWindow } from '../../lib/utils/blogListing';

const CATEGORY_COLORS = {
  'Preparation Tips': 'bg-blue-100 text-blue-800',
  'Subject Guide': 'bg-green-100 text-green-800',
  'Exam Guide': 'bg-purple-100 text-purple-800',
  'Interview Guide': 'bg-pink-100 text-pink-800',
  'Study Skills': 'bg-orange-100 text-orange-800',
  'Current Affairs': 'bg-indigo-100 text-indigo-800',
  'CSS Guide': 'bg-teal-100 text-teal-800'
};

const getCategoryColor = (category) => CATEGORY_COLORS[category] || 'bg-gray-100 text-gray-800';

function ArticleCard({ article, featured = false }) {
  return (
    <Link
      href={`/blog/${article.slug}`}
      className="bg-white rounded-xl shadow-lg hover:shadow-xl transition-all duration-300 border border-gray-100 group overflow-hidden"
    >
      <div className={`${featured ? 'h-48' : 'h-40'} bg-gradient-to-br from-blue-400 to-purple-500 relative`}>
        <div className="absolute inset-0 bg-black/20 group-hover:bg-black/30 transition-colors duration-300"></div>
        <div className="absolute top-4 left-4">
          <span className={`px-3 py-1 rounded-full text-xs font-semibold ${getCategoryColor(article.category)}`}>
            {article.category}
          </span>
        </div>
      </div>
      <div className="p-6">
        <div className="flex items-center text-sm text-gray-500 mb-3">
          <Calendar className="w-4 h-4 mr-2" />
          <span>{article.date}</span>
          <span className="mx-2">•</span>
          <Clock className="w-4 h-4 mr-2" />
          <span>{article.readTime}</span>
        </div>
        <h3 className={`${featured ? 'text-xl' : 'text-lg'} font-bold text-gray-900 mb-3 group-hover:text-blue-600 transition-colors duration-300 leading-tight`}>
          {article.title}
        </h3>
        <p className={`text-gray-600 leading-relaxed mb-4 ${featured ? '' : 'text-sm line-clamp-3'}`}>
          {article.excerpt}
        </p>
        <div className={`flex items-center text-blue-600 font-semibold ${featured ? '' : 'text-sm'}`}>
          <span>{featured ? 'Read More' : 'Read Article'}</span>
          <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-1 transition-transform duration-300" />
        </div>
      </div>
    </Link>
  );
}

function Pagination({ page, totalPages, category }) {
  if (totalPages <= 1) return null;
  const base = 'min-w-10 h-10 px-3 inline-flex items-center justify-center rounded-lg text-sm font-semibold transition-colors';

  return (
    <nav aria-label="Blog pages" className="mt-12 flex flex-wrap items-center justify-center gap-2">
      {page > 1 ? (
        <Link href={blogListHref({ page: page - 1, category })} rel="prev" className={`${base} bg-white border border-gray-200 text-gray-700 hover:bg-gray-100`}>
          <ChevronLeft className="w-4 h-4 mr-1" /> Previous
        </Link>
      ) : null}

      {pageWindow(page, totalPages).map((item, index) =>
        item === 'gap' ? (
          <span key={`gap-${index}`} className="px-2 text-gray-400" aria-hidden="true">…</span>
        ) : item === page ? (
          <span key={item} aria-current="page" className={`${base} bg-gradient-to-r from-blue-600 to-purple-600 text-white`}>
            {item}
          </span>
        ) : (
          <Link key={item} href={blogListHref({ page: item, category })} className={`${base} bg-white border border-gray-200 text-gray-700 hover:bg-gray-100`}>
            {item}
          </Link>
        )
      )}

      {page < totalPages ? (
        <Link href={blogListHref({ page: page + 1, category })} rel="next" className={`${base} bg-white border border-gray-200 text-gray-700 hover:bg-gray-100`}>
          Next <ChevronRight className="w-4 h-4 ml-1" />
        </Link>
      ) : null}
    </nav>
  );
}

const Blog = ({ listing }) => {
  const { articles, featured, categories, category, page, totalPages, total } = listing;
  const showFeatured = page === 1 && !category;

  return (
    <div className="min-h-screen bg-gradient-to-br from-gray-50 to-white">
      {/* Hero Section */}
      <section className="bg-gradient-to-br from-blue-600 via-purple-600 to-blue-700 text-white py-20">
        <div className="max-w-7xl mx-auto px-4">
          <div className="text-center max-w-4xl mx-auto">
            <div className="flex items-center justify-center mb-6">
              <div className="w-20 h-20 bg-white/20 backdrop-blur-lg rounded-2xl flex items-center justify-center">
                <FileText className="w-10 h-10 text-white" />
              </div>
            </div>
            <h1 className="text-5xl lg:text-6xl font-bold mb-6 leading-tight">
              Exam Preparation Articles
            </h1>
            <p className="text-xl lg:text-2xl text-blue-100 leading-relaxed">
              Expert advice, strategies, and insights to help you succeed in competitive exams
            </p>
          </div>
        </div>
      </section>

      {showFeatured && featured.length > 0 && (
        <section className="py-12 bg-white border-b border-gray-200">
          <div className="max-w-7xl mx-auto px-4">
            <h2 className="text-3xl font-bold text-gray-900 mb-8 text-center">
              Latest Articles
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
              {featured.map((article) => (
                <ArticleCard key={article.slug} article={article} featured />
              ))}
            </div>
          </div>
        </section>
      )}

      {/* All Articles */}
      <section id="articles" className="py-20 bg-gradient-to-br from-gray-50 to-blue-50">
        <div className="max-w-7xl mx-auto px-4">
          <div className="text-center mb-12">
            <h2 className="text-4xl font-bold text-gray-900 mb-4">
              {category || 'All Articles'}
            </h2>
            <p className="text-xl text-gray-600 max-w-3xl mx-auto">
              {total} articles{totalPages > 1 ? ` · Page ${page} of ${totalPages}` : ''}
            </p>
          </div>

          {/* Category Filter */}
          <nav aria-label="Article categories" className="flex flex-wrap justify-center gap-3 mb-12">
            {[{ name: '', label: 'All Articles' }, ...categories.map((item) => ({ name: item.name, label: `${item.name} (${item.count})` }))].map((item) => {
              const active = item.name === category;
              return (
                <Link
                  key={item.label}
                  href={blogListHref({ category: item.name })}
                  aria-current={active ? 'page' : undefined}
                  className={`px-4 py-2 rounded-full font-semibold transition-all duration-300 ${
                    active
                      ? 'bg-gradient-to-r from-blue-600 to-purple-600 text-white'
                      : 'bg-white text-gray-700 hover:bg-gray-100 border border-gray-200'
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
            {articles.map((article) => (
              <ArticleCard key={article.slug} article={article} />
            ))}
          </div>

          <Pagination page={page} totalPages={totalPages} category={category} />
        </div>
      </section>

      {/* CTA Section */}
      <section className="py-20 bg-gradient-to-br from-blue-600 to-purple-600 text-white">
        <div className="max-w-4xl mx-auto px-4 text-center">
          <h2 className="text-4xl font-bold mb-6">
            Ready to Put Knowledge into Practice?
          </h2>
          <p className="text-xl text-blue-100 mb-8 leading-relaxed">
            Complement your reading with hands-on practice using our extensive MCQ database and past papers
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <Link
              href="/mcqs"
              className="bg-white text-blue-600 hover:bg-gray-100 font-semibold px-8 py-4 rounded-lg transition-all duration-300 flex items-center justify-center space-x-2 group"
            >
              <BookOpen className="w-5 h-5" />
              <span>Practice MCQs</span>
              <ArrowRight className="w-5 h-5 group-hover:translate-x-1 transition-transform duration-300" />
            </Link>
            <Link
              href="/past-papers"
              className="bg-transparent border-2 border-white text-white hover:bg-white hover:text-blue-600 font-semibold px-8 py-4 rounded-lg transition-all duration-300 flex items-center justify-center space-x-2 group"
            >
              <FileText className="w-5 h-5" />
              <span>Study Past Papers</span>
              <ArrowRight className="w-5 h-5 group-hover:translate-x-1 transition-transform duration-300" />
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
};

export default Blog;
