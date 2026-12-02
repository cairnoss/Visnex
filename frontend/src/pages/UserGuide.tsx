import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  BookOpen,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  ExternalLink,
  Printer,
  Search,
} from "lucide-react";
import { Badge, Button, Card } from "../components/ui/Primitives";
import { GUIDE_CHAPTERS, GuideChapter } from "../data/userGuideChapters";

export const UserGuidePage: React.FC = () => {
  const [search, setSearch] = useState("");
  const [activeId, setActiveId] = useState<string>(GUIDE_CHAPTERS[0].id);
  const [handbookMode, setHandbookMode] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const filteredChapters = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return GUIDE_CHAPTERS;
    return GUIDE_CHAPTERS.filter((ch) => {
      const haystack = [
        ch.title,
        ch.shortTitle,
        ch.summary,
        ...ch.keywords,
        ...ch.steps.map((s) => `${s.title} ${s.detail}`),
        ...(ch.controls || []).map((c) => `${c.name} ${c.description}`),
        ...ch.tips,
        ...(ch.faqs || []).map((f) => `${f.question} ${f.answer}`),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [search]);

  const activeIndex = useMemo(() => {
    const idx = filteredChapters.findIndex((c) => c.id === activeId);
    return idx >= 0 ? idx : 0;
  }, [filteredChapters, activeId]);

  const activeChapter = filteredChapters[activeIndex] ?? null;

  const copySnippet = (key: string, text: string) => {
    try {
      navigator.clipboard?.writeText(text);
    } catch {
      // Clipboard may be unavailable in restricted contexts
    }
    setCopiedKey(key);
    window.setTimeout(() => {
      setCopiedKey((cur) => (cur === key ? null : cur));
    }, 1800);
  };

  const renderChapter = (ch: GuideChapter) => (
    <div key={ch.id} className="space-y-4 break-inside-avoid-page">
      <Card className="space-y-3 border-[#243040] bg-[#131a22]">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Badge tone="green">{ch.badge}</Badge>
              <span className="text-xs font-mono text-[#93a1b3]">Chapter {ch.number} of {GUIDE_CHAPTERS.length}</span>
            </div>
            <h2 className="text-lg font-semibold text-[#e6edf3]">{ch.title}</h2>
          </div>
          <div className="no-print flex flex-wrap gap-2">
            {ch.routes.map((rt) => (
              <Link
                key={rt.to + rt.label}
                to={rt.to}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#2d3b4e] bg-[#19222d] px-2.5 py-1.5 text-xs font-medium text-[#e6edf3] hover:border-[#76b900]/60 hover:text-[#9ee81f]"
              >
                <span>{rt.label}</span>
                <ExternalLink className="h-3.5 w-3.5" />
              </Link>
            ))}
          </div>
        </div>
        <p className="text-sm leading-relaxed text-[#cbd5e1]">{ch.summary}</p>
      </Card>

      <Card className="space-y-3">
        <h3 className="text-sm font-semibold uppercase tracking-wide text-[#9ee81f]">
          Step-by-Step Instructions
        </h3>
        <ol className="space-y-2.5">
          {ch.steps.map((step, i) => (
            <li
              key={step.title}
              className="flex gap-3 rounded-md border border-[#243040] bg-[#0b0f14] p-3"
            >
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#76b900]/20 text-xs font-bold text-[#9ee81f] border border-[#76b900]/40">
                {i + 1}
              </span>
              <div className="space-y-0.5">
                <div className="text-sm font-semibold text-[#e6edf3]">{step.title}</div>
                <p className="text-xs leading-relaxed text-[#cbd5e1]">{step.detail}</p>
              </div>
            </li>
          ))}
        </ol>
      </Card>

      {ch.controls && ch.controls.length > 0 && (
        <Card className="space-y-3">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-[#7dd3fc]">
            Buttons &amp; Controls Reference
          </h3>
          <div className="grid gap-2.5 sm:grid-cols-2">
            {ch.controls.map((ctrl) => (
              <div
                key={ctrl.name}
                className="rounded-md border border-[#243040] bg-[#0b0f14] p-2.5"
              >
                <div className="text-xs font-semibold text-[#e6edf3]">{ctrl.name}</div>
                <p className="mt-1 text-xs leading-relaxed text-[#93a1b3]">{ctrl.description}</p>
              </div>
            ))}
          </div>
        </Card>
      )}

      {ch.codeExamples && ch.codeExamples.length > 0 && (
        <Card className="space-y-3">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-[#fcd34d]">
            Copy-Ready Templates
          </h3>
          <div className="space-y-3">
            {ch.codeExamples.map((ex, idx) => {
              const key = `${ch.id}-code-${idx}`;
              const isCopied = copiedKey === key;
              return (
                <div key={key} className="overflow-hidden rounded-md border border-[#243040] bg-[#070a0e]">
                  <div className="flex items-center justify-between border-b border-[#243040] bg-[#131a22] px-3 py-1.5 text-xs">
                    <span className="font-semibold text-[#e6edf3]">
                      {ex.title} <span className="font-mono text-[#93a1b3]">({ex.language})</span>
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="no-print"
                      onClick={() => copySnippet(key, ex.code)}
                    >
                      {isCopied ? <Check className="h-3.5 w-3.5 text-[#9ee81f]" /> : <Copy className="h-3.5 w-3.5" />}
                      <span>{isCopied ? "Copied" : "Copy"}</span>
                    </Button>
                  </div>
                  <pre className="overflow-x-auto p-3 font-mono text-xs leading-relaxed text-[#cbd5e1]">
                    {ex.code}
                  </pre>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {ch.faqs && ch.faqs.length > 0 && (
        <Card className="space-y-3">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-[#e6edf3]">
            Frequently Asked Questions
          </h3>
          <div className="space-y-2.5">
            {ch.faqs.map((faq) => (
              <div
                key={faq.question}
                className="rounded-md border border-[#243040] bg-[#0b0f14] p-3 space-y-1"
              >
                <div className="text-xs font-semibold text-[#9ee81f]">{faq.question}</div>
                <p className="text-xs leading-relaxed text-[#cbd5e1]">{faq.answer}</p>
              </div>
            ))}
          </div>
        </Card>
      )}

      {ch.tips.length > 0 && (
        <Card className="border-[#76b900]/30 bg-[#76b900]/5 space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#9ee81f]">
            Operator Tips
          </h3>
          <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-[#cbd5e1]">
            {ch.tips.map((tip) => (
              <li key={tip}>{tip}</li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className="mt-0.5 rounded-lg border border-[#76b900]/40 bg-[#76b900]/15 p-2 text-[#9ee81f]">
            <BookOpen className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-semibold text-[#e6edf3]">Operator Booklet &amp; User Guide</h1>
            <p className="text-xs text-[#93a1b3]">
              Built-in step-by-step manual covering cameras, live ROI drawing, TensorRT models, custom Python plugins, pipelines, and operations
            </p>
          </div>
        </div>

        <div className="no-print flex flex-wrap items-center gap-2">
          <div className="flex rounded-md border border-[#243040] bg-[#131a22] p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setHandbookMode(false)}
              className={`rounded px-2.5 py-1 cursor-pointer ${
                !handbookMode ? "bg-[#76b900] font-semibold text-[#0b0f14]" : "text-[#cbd5e1] hover:bg-[#19222d]"
              }`}
            >
              Booklet View
            </button>
            <button
              type="button"
              onClick={() => setHandbookMode(true)}
              className={`rounded px-2.5 py-1 cursor-pointer ${
                handbookMode ? "bg-[#76b900] font-semibold text-[#0b0f14]" : "text-[#cbd5e1] hover:bg-[#19222d]"
              }`}
            >
              Full Handbook
            </button>
          </div>
          <Button size="sm" variant="secondary" onClick={() => window.print()}>
            <Printer className="h-3.5 w-3.5" />
            <span>Print Booklet</span>
          </Button>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-4">
        <div className="no-print space-y-3 lg:col-span-1">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-[#93a1b3]" />
            <input
              type="search"
              aria-label="Search user guide"
              placeholder="Search chapters, buttons, ROI…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full rounded-md border border-[#2d3b4e] bg-[#131a22] py-2 pl-8 pr-3 text-xs text-[#e6edf3] placeholder-[#93a1b3]"
            />
          </div>

          <Card className="p-2">
            <div className="px-2 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#93a1b3]">
              Chapters ({filteredChapters.length})
            </div>
            <nav aria-label="Booklet chapters" className="space-y-1">
              {filteredChapters.map((ch) => {
                const isActive = !handbookMode && activeChapter?.id === ch.id;
                return (
                  <button
                    key={ch.id}
                    type="button"
                    onClick={() => {
                      setActiveId(ch.id);
                      setHandbookMode(false);
                    }}
                    className={`flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left text-xs transition-colors cursor-pointer ${
                      isActive
                        ? "border border-[#76b900]/40 bg-[#76b900]/15 font-semibold text-[#9ee81f]"
                        : "text-[#cbd5e1] hover:bg-[#19222d]"
                    }`}
                  >
                    <span className="truncate">{ch.title}</span>
                  </button>
                );
              })}
              {filteredChapters.length === 0 && (
                <div className="px-2 py-3 text-xs text-[#93a1b3]">No chapters match "{search}".</div>
              )}
            </nav>
          </Card>
        </div>

        <div className="space-y-5 lg:col-span-3">
          {filteredChapters.length === 0 ? (
            <Card>
              <p className="text-sm text-[#93a1b3]">
                No guide sections matched <span className="font-mono text-[#e6edf3]">"{search}"</span>. Clear the search box to browse all 9 chapters.
              </p>
            </Card>
          ) : handbookMode ? (
            <div className="space-y-8">{filteredChapters.map((ch) => renderChapter(ch))}</div>
          ) : (
            activeChapter && (
              <>
                {renderChapter(activeChapter)}

                <div className="no-print flex items-center justify-between rounded-lg border border-[#243040] bg-[#131a22] px-4 py-3">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={activeIndex <= 0}
                    onClick={() => setActiveId(filteredChapters[activeIndex - 1].id)}
                  >
                    <ChevronLeft className="h-4 w-4" />
                    <span>Previous Chapter</span>
                  </Button>
                  <span className="text-xs font-mono text-[#93a1b3]">
                    Page {activeIndex + 1} / {filteredChapters.length}
                  </span>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={activeIndex >= filteredChapters.length - 1}
                    onClick={() => setActiveId(filteredChapters[activeIndex + 1].id)}
                  >
                    <span>Next Chapter</span>
                    <ChevronRight className="h-4 w-4" />
                  </Button>
                </div>
              </>
            )
          )}
        </div>
      </div>
    </div>
  );
};
