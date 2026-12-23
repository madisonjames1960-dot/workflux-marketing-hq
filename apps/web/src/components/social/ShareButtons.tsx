"use client";

import { useState } from "react";

import { platformOf, postText, shareTarget, type Platform } from "@/lib/shareLinks";

const DEFAULTS: Platform[] = ["whatsapp", "x", "instagram", "facebook"];

/** "Post it" buttons for one draft: open the app with the text ready, or copy then open. */
export function ShareButtons({ text, platform }: { text: string; platform?: unknown }) {
  const [copied, setCopied] = useState(false);
  const main = platformOf(platform);
  const list: Platform[] = main ? [main] : DEFAULTS;

  async function go(p: Platform) {
    const target = shareTarget(p, text);
    if (target.copyFirst) {
      try {
        await navigator.clipboard.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 4000);
      } catch {
        /* the app still opens; the person can copy by hand */
      }
    }
    window.open(target.href, "_blank", "noopener,noreferrer");
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 4000);
    } catch {
      /* ignore */
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      {list.map((p) => (
        <button
          key={p}
          type="button"
          onClick={() => go(p)}
          className="min-h-9 rounded-lg border border-slate-300 bg-surface px-3 text-xs font-semibold text-ink hover:border-brand-500 hover:text-brand-300"
        >
          {shareTarget(p, text).label}
        </button>
      ))}
      <button type="button" onClick={copy} className="min-h-9 rounded-lg px-3 text-xs font-semibold text-brand-400 hover:bg-brand-50">
        Copy text
      </button>
      {copied && <span className="text-xs text-green-700" role="status">Copied — paste it in the app.</span>}
    </div>
  );
}

/** Share buttons for every post in an AI result that has posts or messages. */
export function ShareFromOutput({ output }: { output: Record<string, unknown> | null }) {
  if (!output) return null;
  const items = (["posts", "messages", "ads", "variants"] as const)
    .flatMap((k) => (Array.isArray(output[k]) ? (output[k] as unknown[]) : []))
    .filter((x): x is Record<string, unknown> => !!x && typeof x === "object");
  const usable = items.map((p) => ({ p, text: postText(p) })).filter((x) => x.text);
  if (usable.length === 0) return null;
  return (
    <div className="mt-3 flex flex-col gap-3 border-t border-slate-100 pt-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted">Post it yourself</p>
      {usable.map(({ p, text }, i) => (
        <div key={i} className="flex flex-col gap-1">
          <p className="line-clamp-2 text-xs text-muted">{text}</p>
          <ShareButtons text={text} platform={p.platform ?? p.channel} />
        </div>
      ))}
    </div>
  );
}
