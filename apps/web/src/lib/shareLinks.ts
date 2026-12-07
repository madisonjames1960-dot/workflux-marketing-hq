/**
 * One-tap posting without any paid API: open the platform with the post already typed.
 * The owner still taps "Post" there. Nothing is sent from our server. Platforms that do not
 * accept ready text (Instagram, TikTok, Facebook) get the text copied, then the app opens.
 */
export type Platform = "x" | "linkedin" | "whatsapp" | "threads" | "facebook" | "instagram" | "tiktok";

export function platformOf(channel: unknown): Platform | null {
  const c = String(channel ?? "").toLowerCase().trim();
  if (c === "x" || c.startsWith("x ") || c.includes("twitter")) return "x";
  if (c.includes("linkedin")) return "linkedin";
  if (c.includes("whatsapp")) return "whatsapp";
  if (c.includes("threads")) return "threads";
  if (c.includes("facebook")) return "facebook";
  if (c.includes("instagram")) return "instagram";
  if (c.includes("tiktok")) return "tiktok";
  return null;
}

export type ShareTarget = { label: string; href: string; copyFirst: boolean };

export function shareTarget(platform: Platform, text: string): ShareTarget {
  const t = encodeURIComponent(text);
  switch (platform) {
    case "x":
      return { label: "Post on X", href: `https://x.com/intent/post?text=${t}`, copyFirst: false };
    case "whatsapp":
      return { label: "Share on WhatsApp", href: `https://wa.me/?text=${t}`, copyFirst: false };
    case "threads":
      return { label: "Post on Threads", href: `https://www.threads.net/intent/post?text=${t}`, copyFirst: false };
    case "linkedin":
      // LinkedIn may not always fill the text in, so we also copy it.
      return { label: "Post on LinkedIn", href: `https://www.linkedin.com/feed/?shareActive=true&text=${t}`, copyFirst: true };
    case "facebook":
      return { label: "Copy and open Facebook", href: "https://www.facebook.com/", copyFirst: true };
    case "instagram":
      return { label: "Copy and open Instagram", href: "https://www.instagram.com/", copyFirst: true };
    case "tiktok":
      return { label: "Copy and open TikTok", href: "https://www.tiktok.com/upload", copyFirst: true };
  }
}

/** Caption plus hashtags, ready to paste. */
export function postText(post: Record<string, unknown>): string {
  const caption = String(post.caption ?? post.text ?? post.message ?? "").trim();
  const tags = Array.isArray(post.hashtags) ? post.hashtags.map(String).join(" ") : "";
  return [caption, tags].filter(Boolean).join("\n\n");
}
