"use client";

import { useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { SelectField } from "@/components/ui/Field";
import { ApiError, api, upload } from "@/lib/api";
import { fileSize, type Asset, type BrandProfile } from "@/lib/types";

const KINDS = [
  { value: "logo", label: "Logo" },
  { value: "image", label: "Image or photo" },
  { value: "brand_guidelines", label: "Brand guidelines (PDF or Word)" },
  { value: "other", label: "Other" },
];
const KIND_LABEL: Record<string, string> = Object.fromEntries(KINDS.map((k) => [k.value, k.label]));

export function FilesTab({
  assets,
  brand,
  canEdit,
  onChanged,
}: {
  assets: Asset[];
  brand: BrandProfile;
  canEdit: boolean;
  onChanged: () => void;
}) {
  const [kind, setKind] = useState("logo");
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);

  async function run(label: string, fn: () => Promise<unknown>, success: string) {
    setBusy(label);
    setMessage(null);
    try {
      await fn();
      setMessage({ tone: "success", text: success });
      onChanged();
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Something went wrong." });
    } finally {
      setBusy(null);
    }
  }

  function onPick(file: File | undefined) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("kind", kind);
    run(
      "upload",
      async () => {
        const asset = await upload<Asset>("/api/brand-assets", form);
        if (kind === "logo" && !brand.logo_asset_id) {
          await api("/api/brand-profile", { method: "PATCH", body: { logo_asset_id: asset.id } });
        }
      },
      `${file.name} uploaded.`,
    ).finally(() => {
      if (input.current) input.current.value = "";
    });
  }

  return (
    <div className="flex flex-col gap-4">
      {message && <Alert tone={message.tone}>{message.text}</Alert>}
      {canEdit && (
        <Card title="Upload a file" description="Images: PNG, JPG or WebP. Documents: PDF or Word. Up to 15 MB.">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <SelectField label="What is it?" className="sm:w-72" value={kind} onChange={(e) => setKind(e.target.value)} options={KINDS} />
            <input
              ref={input}
              type="file"
              className="sr-only"
              id="asset-file"
              accept={kind === "brand_guidelines" || kind === "other" ? ".png,.jpg,.jpeg,.webp,.pdf,.docx" : ".png,.jpg,.jpeg,.webp"}
              onChange={(e) => onPick(e.target.files?.[0])}
            />
            <Button type="button" loading={busy === "upload"} onClick={() => input.current?.click()}>
              Choose file
            </Button>
          </div>
        </Card>
      )}

      {assets.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-muted">No brand files yet.</p>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {assets.map((a) => {
            const isImage = a.content_type.startsWith("image/");
            const isLogo = brand.logo_asset_id === a.id;
            return (
              <li key={a.id} className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-surface">
                <div className="flex h-36 items-center justify-center bg-slate-50 p-3">
                  {isImage ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={`/api/brand-assets/${a.id}/file`} alt={a.title} className="max-h-full max-w-full object-contain" loading="lazy" />
                  ) : (
                    <span className="text-3xl" aria-hidden>
                      📄
                    </span>
                  )}
                </div>
                <div className="flex flex-1 flex-col gap-2 p-3">
                  <p className="truncate text-sm font-medium" title={a.title}>
                    {a.title}
                  </p>
                  <div className="flex flex-wrap gap-1">
                    <Badge>{KIND_LABEL[a.kind]}</Badge>
                    {isLogo && <Badge tone="green">Main logo</Badge>}
                    <Badge>{fileSize(a.size_bytes)}</Badge>
                  </div>
                  <div className="mt-auto flex flex-wrap gap-2 pt-1">
                    <a href={`/api/brand-assets/${a.id}/file`} target="_blank" rel="noopener" className="inline-flex min-h-10 items-center rounded-lg px-3 text-sm font-medium text-brand-400 hover:bg-brand-50">
                      Open
                    </a>
                    {canEdit && isImage && !isLogo && (
                      <Button
                        variant="ghost"
                        loading={busy === `logo-${a.id}`}
                        onClick={() => run(`logo-${a.id}`, () => api("/api/brand-profile", { method: "PATCH", body: { logo_asset_id: a.id } }), "Main logo updated.")}
                      >
                        Use as logo
                      </Button>
                    )}
                    {canEdit &&
                      (confirmDelete === a.id ? (
                        <Button
                          variant="danger"
                          loading={busy === `del-${a.id}`}
                          onClick={() => run(`del-${a.id}`, () => api(`/api/brand-assets/${a.id}`, { method: "DELETE" }), "File deleted.").then(() => setConfirmDelete(null))}
                        >
                          Confirm delete
                        </Button>
                      ) : (
                        <Button variant="ghost" onClick={() => setConfirmDelete(a.id)}>
                          Delete
                        </Button>
                      ))}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
