"use client";

import React from 'react';
import Link from 'next/link';
import {
  ArrowLeft,
  Clock,
  BookOpen,
  CheckCircle,
  Calendar,
  FileText,
  Users
} from 'lucide-react';
import { parseBlogBody } from '../../lib/utils/blogContent';
import { blogQuestionPath, getBlogQuestionPages, toPlainText } from '../../lib/utils/blogQuestions';

// questionPagesSlug is set only when this article is the published file the
// question pages are built from, so every link drawn has a page behind it.
const BlogArticleDetail = ({ article, questionPagesSlug }) => {
  if (!article) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-gray-50 to-white flex items-center justify-center">
        <div className="text-center">
          <h1 className="text-4xl font-bold text-gray-900 mb-4">Article Not Found</h1>
          <Link href="/blog" className="text-blue-600 hover:text-blue-700">
            Back to Blog
          </Link>
        </div>
      </div>
    );
  }

  const getCategoryColor = (category) => {
    const colors = {
      'Preparation Tips': 'from-blue-500 to-blue-600',
      'Subject Guide': 'from-green-500 to-green-600',
      'Exam Guide': 'from-purple-500 to-purple-600',
      'Interview Guide': 'from-pink-500 to-pink-600',
      'Study Skills': 'from-orange-500 to-orange-600',
      'Current Affairs': 'from-indigo-500 to-indigo-600',
      'CSS Guide': 'from-teal-500 to-teal-600'
    };
    return colors[article.category] || 'from-blue-500 to-blue-600';
  };

  const getSectionTables = (section) => {
    if (section.tables?.length) return section.tables;
    if (section.table) return [section.table];
    return [];
  };

  const dynamicBlocks = article.body ? parseBlogBody(article.body) : [];
  // Question number -> its own page, for questions that have one.
  const questionPages = new Map(
    questionPagesSlug && article.body
      ? getBlogQuestionPages(questionPagesSlug, article.body).map((item) => [item.number, blogQuestionPath(questionPagesSlug, item.slug)])
      : []
  );
  const wordTheme = {
    navy: '#0B2A4A',
    green: '#16865A',
    gray: '#5C6770',
    lightBlue: '#EDF3F8',
    lightGreen: '#EAF6F0',
    pale: '#F7FAFC',
    amber: '#FFF8E1'
  };
  const mcqLabel = /past paper/i.test(article.title) ? 'Past Paper MCQ' : 'MCQ Practice';

  const renderInlineText = (text = '') => {
    const parts = [];
    const pattern = /(\[([^\]]+)\]\((https?:\/\/[^)\s]+|\/[^)\s]+)\)|<br\s*\/?>|\*\*([^*]+)\*\*)/gi;
    let lastIndex = 0;
    let match;

    while ((match = pattern.exec(text)) !== null) {
      if (match.index > lastIndex) {
        parts.push(text.slice(lastIndex, match.index));
      }

      if (match[0].toLowerCase().startsWith('<br')) {
        parts.push(<br key={`br-${match.index}`} />);
      } else if (match[0].startsWith('**')) {
        parts.push(<strong key={`strong-${match.index}`}>{match[4]}</strong>);
      } else {
        const href = match[3];
        const isExternal = href.startsWith('http');
        parts.push(
          <Link
            key={`${href}-${match.index}`}
            href={href}
            className="font-semibold text-blue-700 underline decoration-blue-200 underline-offset-4 hover:text-blue-800 hover:decoration-blue-500"
            {...(isExternal ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
          >
            {match[2]}
          </Link>
        );
      }

      lastIndex = pattern.lastIndex;
    }

    if (lastIndex < text.length) {
      parts.push(text.slice(lastIndex));
    }

    return parts;
  };

  const isMcqTable = (block) => {
    const headers = block.headers.map((header) => header.toLowerCase());
    return (
      headers.some((header) => header.includes('question') && header.includes('option')) &&
      headers.some((header) => header.includes('answer'))
    );
  };

  const splitQuestionAndOptions = (text = '') => {
    const parts = text
      .split(/<br\s*\/?>/i)
      .map((part) => part.trim())
      .filter(Boolean);
    const optionsStart = parts.findIndex((part) => /^[A-E][.)]\s+/.test(part));

    if (optionsStart === -1) {
      return { question: text, options: [] };
    }

    return {
      question: parts.slice(0, optionsStart).join(' '),
      options: parts.slice(optionsStart)
    };
  };

  const getAnswerKey = (answer = '') => {
    const cleanAnswer = answer.trim().replace(/^\*\*|\*\*$/g, '');
    const match = cleanAnswer.match(/^([A-E])[.)]/);
    return match ? match[1] : '';
  };

  const renderDynamicBlock = (block, index) => {
    if (block.type === 'heading') {
      return (
        <h2
          key={index}
          className="mt-12 mb-5 border-b-2 pb-3 text-3xl font-bold"
          style={{ color: wordTheme.navy, borderColor: wordTheme.green }}
        >
          {block.text}
        </h2>
      );
    }

    if (block.type === 'subheading') {
      return (
        <h3 key={index} className="mt-8 mb-4 text-2xl font-bold" style={{ color: wordTheme.green }}>
          {block.text}
        </h3>
      );
    }

    if (block.type === 'caption') {
      return (
        <p key={index} className="mt-[-1rem] mb-8 text-center text-sm font-medium italic" style={{ color: wordTheme.gray }}>
          {renderInlineText(block.text)}
        </p>
      );
    }

    if (block.type === 'list') {
      const ListTag = block.ordered ? 'ol' : 'ul';
      return (
        <ListTag
          key={index}
          className={`${block.ordered ? 'list-decimal' : 'list-disc'} mb-6 space-y-2 pl-6 text-lg leading-relaxed marker:font-bold`}
          style={{ color: wordTheme.gray }}
        >
          {block.items.map((item, itemIndex) => (
            <li key={itemIndex}>{renderInlineText(item)}</li>
          ))}
        </ListTag>
      );
    }

    if (block.type === 'image') {
      return (
        <figure key={index} className="my-8 overflow-hidden rounded-xl border bg-slate-50 shadow-md" style={{ borderColor: '#d7e5ee' }}>
          <img
            src={block.src}
            alt={block.alt || article.title}
            className="h-auto w-full object-cover"
            loading={index === 0 ? 'eager' : 'lazy'}
          />
        </figure>
      );
    }

    if (block.type === 'callout') {
      return (
        <div
          key={index}
          className="my-8 rounded-xl border-l-4 px-5 py-4 text-lg font-medium leading-relaxed shadow-sm"
          style={{ backgroundColor: wordTheme.lightGreen, borderColor: wordTheme.green, color: wordTheme.navy }}
        >
          {renderInlineText(block.text)}
        </div>
      );
    }

    if (block.type === 'table') {
      if (block.headers.length === 1 && block.rows.length === 0) {
        return (
          <div
            key={index}
            className="my-8 rounded-xl border-l-4 px-5 py-4 text-lg font-medium leading-relaxed shadow-sm"
            style={{ backgroundColor: wordTheme.lightGreen, borderColor: wordTheme.green, color: wordTheme.navy }}
          >
            {renderInlineText(block.headers[0])}
          </div>
        );
      }

      if (isMcqTable(block)) {
        const explanationIndex = block.headers.findIndex((header) => header.toLowerCase().includes('explanation'));

        return (
          <div key={index} className="my-10 space-y-5">
            {block.rows.map((row, rowIndex) => {
              const number = row[0] || rowIndex + 1;
              const { question, options } = splitQuestionAndOptions(row[1] || '');
              const answer = row[2] || '';
              const answerKey = getAnswerKey(answer);
              const explanation = explanationIndex >= 0 ? row[explanationIndex] : '';
              const questionPath = questionPages.get(String(number).replace(/\D/g, ''));

              return (
                <article
                  key={rowIndex}
                  id={`q${String(number).replace(/\D/g, '')}`}
                  className="scroll-mt-24 overflow-hidden rounded-lg border bg-white shadow-sm"
                  style={{ borderColor: '#d7e5ee' }}
                >
                  <div className="flex items-center justify-between gap-4 border-b px-5 py-3" style={{ backgroundColor: wordTheme.lightBlue, borderColor: '#d7e5ee' }}>
                    <div className="flex items-center gap-3">
                      <span className="flex h-9 min-w-9 items-center justify-center rounded-full text-sm font-bold text-white" style={{ backgroundColor: wordTheme.navy }}>
                        Q{number}
                      </span>
                      <span className="text-sm font-semibold uppercase" style={{ color: wordTheme.green }}>
                        {mcqLabel}
                      </span>
                    </div>
                    {answerKey && (
                      <span className="rounded-full px-3 py-1 text-sm font-bold" style={{ backgroundColor: wordTheme.lightGreen, color: wordTheme.green }}>
                        Answer {answerKey}
                      </span>
                    )}
                  </div>

                  <div className="px-5 py-5">
                    <p className="mb-5 text-lg font-semibold leading-relaxed" style={{ color: wordTheme.navy }}>
                      {questionPath ? (
                        // Plain text here: a markdown link inside the question would nest <a> tags.
                        <Link href={questionPath} className="hover:underline decoration-blue-300 underline-offset-4">
                          {toPlainText(question)}
                        </Link>
                      ) : renderInlineText(question)}
                    </p>

                    {options.length > 0 && (
                      <div className="grid gap-3">
                        {options.map((option, optionIndex) => {
                          const optionKey = option.match(/^([A-E])[.)]/)?.[1] || '';
                          const isCorrect = answerKey && optionKey === answerKey;

                          return (
                            <div
                              key={optionIndex}
                              className="flex gap-3 rounded-md border px-4 py-3 text-base leading-relaxed"
                              style={{
                                backgroundColor: isCorrect ? wordTheme.lightGreen : wordTheme.pale,
                                borderColor: isCorrect ? '#9dd7bd' : '#e7eef3',
                                color: isCorrect ? wordTheme.green : wordTheme.gray,
                                fontWeight: isCorrect ? 700 : 500
                              }}
                            >
                              <span className="font-bold" style={{ color: isCorrect ? wordTheme.green : wordTheme.navy }}>
                                {optionKey || String.fromCharCode(65 + optionIndex)}.
                              </span>
                              <span>{renderInlineText(option.replace(/^[A-E][.)]\s+/, ''))}</span>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {answer && (
                      <div className="mt-5 flex items-start gap-3 rounded-md px-4 py-3" style={{ backgroundColor: wordTheme.amber, color: wordTheme.navy }}>
                        <CheckCircle className="mt-1 h-5 w-5 flex-none" style={{ color: wordTheme.green }} />
                        <div>
                          <p className="text-sm font-bold uppercase" style={{ color: wordTheme.green }}>
                            Correct Answer
                          </p>
                          <p className="mt-1 text-base font-semibold leading-relaxed">{renderInlineText(answer)}</p>
                        </div>
                      </div>
                    )}

                    {explanation && (
                      <div className="mt-4 rounded-md border-l-4 px-4 py-3" style={{ backgroundColor: '#FFFFFF', borderColor: wordTheme.navy }}>
                        <p className="text-sm font-bold uppercase" style={{ color: wordTheme.navy }}>
                          Explanation
                        </p>
                        <p className="mt-1 text-base leading-relaxed" style={{ color: wordTheme.gray }}>
                          {renderInlineText(explanation)}
                        </p>
                      </div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        );
      }

      return (
        <div key={index} className="my-8 overflow-x-auto rounded-lg border shadow-sm" style={{ borderColor: '#d7e5ee' }}>
          <table className="min-w-full border-collapse text-left text-sm" style={{ color: wordTheme.navy }}>
            <thead>
              <tr style={{ backgroundColor: wordTheme.navy }}>
                {block.headers.map((header, headerIndex) => (
                  <th key={headerIndex} scope="col" className="whitespace-nowrap border-b px-4 py-3 font-semibold text-white" style={{ borderColor: wordTheme.navy }}>
                    {header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex} style={{ backgroundColor: rowIndex % 2 === 0 ? '#FFFFFF' : wordTheme.pale }}>
                  {block.headers.map((_, cellIndex) => (
                    <td
                      key={cellIndex}
                      className="border-b px-4 py-3 align-top leading-relaxed"
                      style={{
                        borderColor: '#e7eef3',
                        backgroundColor: cellIndex === 2 ? wordTheme.lightGreen : undefined,
                        color: cellIndex === 2 ? wordTheme.green : cellIndex === 3 ? wordTheme.gray : wordTheme.navy,
                        fontWeight: cellIndex === 0 || cellIndex === 2 ? 700 : 400,
                        minWidth: cellIndex === 1 ? '18rem' : undefined
                      }}
                    >
                      {renderInlineText(row[cellIndex] || '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }

    return (
      <p key={index} className="mb-6 whitespace-pre-line text-lg leading-relaxed" style={{ color: wordTheme.gray }}>
        {renderInlineText(block.text)}
      </p>
    );
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-gray-50 to-white">
      {/* Header */}
      <section className={`bg-gradient-to-r ${getCategoryColor(article.category)} text-white py-16`}>
        <div className="max-w-4xl mx-auto px-4">
          <Link
            href="/blog"
            className="inline-flex items-center text-white/90 hover:text-white mb-6 transition-colors duration-300"
          >
            <ArrowLeft className="w-5 h-5 mr-2" />
            Back to Blog
          </Link>

          <div className="flex items-center space-x-4 mb-4">
            <span className="px-4 py-1 bg-white/20 backdrop-blur-lg rounded-full text-sm font-semibold">
              {article.category}
            </span>
            <div className="flex items-center space-x-2 text-white/90">
              <Calendar className="w-4 h-4" />
              <span>{article.date}</span>
            </div>
            <div className="flex items-center space-x-2 text-white/90">
              <Clock className="w-4 h-4" />
              <span>{article.readTime} read</span>
            </div>
          </div>

          <h1 className="text-4xl lg:text-5xl font-bold mb-6 leading-tight">
            {article.title}
          </h1>
          <p className="text-white/90">By {article.author || 'McqsBase Team'} · <Link href="/editorial-policy" className="underline">Editorial policy and corrections</Link></p>
        </div>
      </section>

      {/* Content */}
      <section className="py-12">
        <div className="max-w-4xl mx-auto px-4">
          {article.content?.sections ? article.content.sections.map((section, sectionIndex) => (
            <div key={sectionIndex} className="mb-12">
              <div className="bg-white rounded-xl shadow-lg p-8 border border-gray-100">
                <h2 className="text-3xl font-bold text-gray-900 mb-6 flex items-center">
                  <div className={`w-10 h-10 bg-gradient-to-r ${getCategoryColor(article.category)} rounded-lg flex items-center justify-center text-white mr-4`}>
                    {sectionIndex + 1}
                  </div>
                  {section.title}
                </h2>

                {section.content && (
                  <p className="text-lg text-gray-700 leading-relaxed mb-6 whitespace-pre-line">
                    {section.content}
                  </p>
                )}

                {getSectionTables(section).map((tbl, tblIndex) => (
                  <div key={tblIndex} className="mb-6 overflow-x-auto rounded-lg border border-gray-200 shadow-sm">
                    {tbl.caption && (
                      <p className="px-4 py-2 text-sm font-semibold text-gray-700 bg-gray-50 border-b border-gray-200">
                        {tbl.caption}
                      </p>
                    )}
                    <table className="min-w-full text-left text-sm text-gray-800 border-collapse">
                      <thead>
                        <tr className="bg-gradient-to-r from-slate-100 to-slate-50">
                          {tbl.headers.map((header, hi) => (
                            <th
                              key={hi}
                              scope="col"
                              className="border-b border-gray-200 px-4 py-3 font-semibold text-gray-900 whitespace-nowrap"
                            >
                              {header}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {tbl.rows.map((row, ri) => (
                          <tr
                            key={ri}
                            className={ri % 2 === 0 ? 'bg-white' : 'bg-slate-50/80'}
                          >
                            {row.map((cell, ci) => (
                              <td
                                key={ci}
                                className="border-b border-gray-100 px-4 py-3 align-top whitespace-pre-line"
                              >
                                {cell}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ))}

                {section.subsections && section.subsections.map((subsection, subIndex) => (
                  <div key={subIndex} className="mb-6 pl-6 border-l-4 border-blue-500">
                    <h3 className="text-xl font-bold text-gray-900 mb-3">
                      {subsection.title}
                    </h3>
                    <p className="text-gray-700 leading-relaxed whitespace-pre-line">
                      {subsection.content}
                    </p>
                  </div>
                ))}

                {section.tips && (
                  <div className="mt-6 bg-blue-50 rounded-lg p-6 border border-blue-200">
                    <h3 className="text-xl font-bold text-gray-900 mb-4 flex items-center">
                      <CheckCircle className="w-6 h-6 text-blue-600 mr-2" />
                      Key Points
                    </h3>
                    <ul className="space-y-3">
                      {section.tips.map((tip, tipIndex) => (
                        <li key={tipIndex} className="flex items-start space-x-3">
                          <CheckCircle className="w-5 h-5 text-blue-600 mt-0.5 flex-shrink-0" />
                          <span className="text-gray-700 leading-relaxed">{tip}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            </div>
          )) : (
            <article className="mb-12 rounded-xl border bg-white p-6 shadow-lg md:p-10" style={{ borderColor: '#d7e5ee' }}>
              <div className="prose max-w-none">
                {dynamicBlocks.map(renderDynamicBlock)}
              </div>
            </article>
          )}

          {/* Additional Resources */}
          <div className={`bg-gradient-to-r ${getCategoryColor(article.category)} rounded-xl shadow-lg p-8 text-white mb-12`}>
            <h2 className="text-2xl font-bold mb-4">Ready to Start Practicing?</h2>
            <p className="text-white/90 mb-6 leading-relaxed">
              Put your knowledge into practice with our comprehensive collection of MCQs and past papers.
            </p>
            <div className="flex flex-col sm:flex-row gap-4">
              <Link
                href="/mcqs"
                className="bg-white text-gray-900 hover:bg-gray-100 font-semibold px-6 py-3 rounded-lg transition-all duration-300 flex items-center justify-center space-x-2"
              >
                <BookOpen className="w-5 h-5" />
                <span>Practice MCQs</span>
              </Link>
              <Link
                href="/past-papers"
                className="bg-transparent border-2 border-white text-white hover:bg-white hover:text-gray-900 font-semibold px-6 py-3 rounded-lg transition-all duration-300 flex items-center justify-center space-x-2"
              >
                <FileText className="w-5 h-5" />
                <span>View Past Papers</span>
              </Link>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};

export default BlogArticleDetail;
