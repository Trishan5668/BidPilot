"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  Company,
  CompanyDocument,
  Product,
  ProductSourceDocument,
  ProductWithDocuments,
} from "@/lib/api";

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function parseSpecifications(value: string): Record<string, unknown> {
  const parsed: unknown = JSON.parse(value);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("Specifications must be a JSON object.");
  }
  return parsed as Record<string, unknown>;
}

function currentAndVerified(document: ProductSourceDocument) {
  return (
    document.status === "verified" &&
    (!document.expires_on || new Date(document.expires_on).getTime() >= Date.now())
  );
}

export default function ProductsWorkspace({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [companyDocuments, setCompanyDocuments] = useState<CompanyDocument[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [selectedProductId, setSelectedProductId] = useState("");
  const [selectedProduct, setSelectedProduct] = useState<ProductWithDocuments | null>(null);
  const [createName, setCreateName] = useState("");
  const [createSku, setCreateSku] = useState("");
  const [createSpecifications, setCreateSpecifications] = useState("{}");
  const [editName, setEditName] = useState("");
  const [editSku, setEditSku] = useState("");
  const [editSpecifications, setEditSpecifications] = useState("{}");
  const [documentId, setDocumentId] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!companies.some((company) => company.id === companyId)) {
      setCompanyId(companies[0]?.id ?? "");
    }
  }, [companies, companyId]);

  const loadWorkspace = useCallback(async () => {
    if (!companyId) {
      setProducts([]);
      setCompanyDocuments([]);
      setSelectedProductId("");
      setSelectedProduct(null);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const [nextProducts, nextDocuments] = await Promise.all([
        apiRequest<Product[]>(`/companies/${companyId}/products`),
        apiRequest<CompanyDocument[]>(`/companies/${companyId}/documents`),
      ]);
      setProducts(nextProducts);
      setCompanyDocuments(nextDocuments);
      setSelectedProductId((current) =>
        nextProducts.some((product) => product.id === current)
          ? current
          : (nextProducts[0]?.id ?? ""),
      );
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    setSelectedProductId("");
    setSelectedProduct(null);
    setProducts([]);
    setCompanyDocuments([]);
    void loadWorkspace();
  }, [companyId, loadWorkspace]);

  const loadProduct = useCallback(
    async (productId: string) => {
      if (!companyId || !productId) {
        setSelectedProduct(null);
        return;
      }
      setError("");
      try {
        const product = await apiRequest<ProductWithDocuments>(
          `/companies/${companyId}/products/${productId}`,
        );
        setSelectedProduct(product);
        setEditName(product.name);
        setEditSku(product.sku ?? "");
        setEditSpecifications(JSON.stringify(product.specifications, null, 2));
      } catch (cause) {
        setError(messageFrom(cause));
      }
    },
    [companyId],
  );

  useEffect(() => {
    void loadProduct(selectedProductId);
  }, [loadProduct, selectedProductId]);

  const unlinkedDocuments = useMemo(
    () =>
      companyDocuments.filter(
        (document) =>
          !selectedProduct?.source_documents.some(
            (linked) => linked.document_id === document.id,
          ),
      ),
    [companyDocuments, selectedProduct],
  );

  async function createProduct(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      const created = await apiRequest<Product>(`/companies/${companyId}/products`, {
        method: "POST",
        body: JSON.stringify({
          name: createName,
          sku: createSku || null,
          specifications: parseSpecifications(createSpecifications),
        }),
      });
      setCreateName("");
      setCreateSku("");
      setCreateSpecifications("{}");
      setSelectedProductId(created.id);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function updateProduct(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId || !selectedProduct) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<Product>(
        `/companies/${companyId}/products/${selectedProduct.id}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            name: editName,
            sku: editSku || null,
            specifications: parseSpecifications(editSpecifications),
          }),
        },
      );
      await loadWorkspace();
      await loadProduct(selectedProduct.id);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function linkDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId || !selectedProduct || !documentId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<ProductSourceDocument[]>(
        `/companies/${companyId}/products/${selectedProduct.id}/documents`,
        { method: "POST", body: JSON.stringify({ document_id: documentId }) },
      );
      setDocumentId("");
      await loadProduct(selectedProduct.id);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function unlinkDocument(sourceDocumentId: string) {
    if (!companyId || !selectedProduct) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/products/${selectedProduct.id}/documents/${sourceDocumentId}`,
        { method: "DELETE" },
      );
      await loadProduct(selectedProduct.id);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function reviewProduct(status: "HUMAN_VERIFIED" | "DISPUTED") {
    if (!companyId || !selectedProduct) return;
    setBusy(true);
    setError("");
    try {
      const product = await apiRequest<Product>(
        `/companies/${companyId}/products/${selectedProduct.id}/review`,
        {
          method: "PATCH",
          body: JSON.stringify({
            status,
            review_note: status === "DISPUTED" ? reviewNote : reviewNote || null,
          }),
        },
      );
      setReviewNote("");
      await loadWorkspace();
      await loadProduct(product.id);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function deleteProduct() {
    if (!companyId || !selectedProduct) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/products/${selectedProduct.id}`,
        { method: "DELETE" },
      );
      setSelectedProductId("");
      setSelectedProduct(null);
      await loadWorkspace();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  const inputClass =
    "w-full rounded-lg border border-[#dfe6e1] bg-white px-3 py-2.5 text-xs text-ink outline-none focus:border-forest";

  return (
    <div>
      <div className="mb-6 flex flex-col justify-between gap-4 md:flex-row md:items-end">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">
            Product catalogue
          </p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">
            Organize product specifications.
          </h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-[#78857e]">
            Product data remains unverified until a reviewer checks it against a current,
            human-verified company document.
          </p>
        </div>
        <select
          className={`${inputClass} md:w-64`}
          value={companyId}
          onChange={(event) => {
            setCompanyId(event.target.value);
            setSelectedProductId("");
            setProducts([]);
            setCompanyDocuments([]);
            setSelectedProduct(null);
          }}
          aria-label="Select company"
        >
          <option value="">Select a company</option>
          {companies.map((company) => (
            <option key={company.id} value={company.id}>{company.name}</option>
          ))}
        </select>
      </div>

      {error && (
        <div role="alert" className="mb-5 rounded-xl border border-[#f1d2c7] bg-[#fff7f4] px-4 py-3 text-sm text-[#934e37]">
          {error}
        </div>
      )}
      {loading && <p className="mb-4 text-xs text-[#78857e]">Loading catalogue…</p>}
      {!companyId ? (
        <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
          <h2 className="text-sm font-semibold text-ink">Create a company workspace first</h2>
          <p className="mt-2 text-xs text-[#78857e]">Products are isolated to the selected company.</p>
        </section>
      ) : (
        <div className="grid gap-5 xl:grid-cols-[320px_minmax(0,1fr)]">
          <div className="space-y-5">
            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <h2 className="text-sm font-semibold text-ink">Add product</h2>
              <form className="mt-4 space-y-3" onSubmit={(event) => void createProduct(event)}>
                <input className={inputClass} value={createName} onChange={(event) => setCreateName(event.target.value)} placeholder="Product name" required maxLength={200} />
                <input className={inputClass} value={createSku} onChange={(event) => setCreateSku(event.target.value)} placeholder="SKU (optional)" maxLength={100} />
                <label className="block text-[10px] font-medium text-[#748178]">
                  Specifications as JSON
                  <textarea className={`${inputClass} mt-1 font-mono`} value={createSpecifications} onChange={(event) => setCreateSpecifications(event.target.value)} rows={5} />
                </label>
                <button className="w-full rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white disabled:opacity-50" type="submit" disabled={busy}>
                  {busy ? "Saving…" : "Add product"}
                </button>
              </form>
            </section>
            <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-ink">Products</h2>
                <span className="text-[10px] text-[#87938c]">{products.length}</span>
              </div>
              {products.length ? (
                <div className="mt-3 space-y-2">
                  {products.map((product) => (
                    <button
                      key={product.id}
                      className={`w-full rounded-lg border p-3 text-left ${
                        product.id === selectedProductId
                          ? "border-[#9cc2aa] bg-[#f1f7f2]"
                          : "border-[#edf1ee] hover:bg-[#f8faf8]"
                      }`}
                      onClick={() => setSelectedProductId(product.id)}
                    >
                      <p className="text-xs font-semibold text-ink">{product.name}</p>
                      <p className="mt-1 text-[10px] text-[#78857e]">
                        {product.sku || "No SKU"} · {product.review_status.replace(/_/g, " ")}
                      </p>
                    </button>
                  ))}
                </div>
              ) : (
                <p className="mt-3 text-xs text-[#87938c]">No products in this catalogue yet.</p>
              )}
            </section>
          </div>

          {selectedProduct ? (
            <div className="space-y-5">
              <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
                <div className="flex flex-col justify-between gap-3 md:flex-row md:items-start">
                  <div>
                    <p className="text-[10px] font-semibold uppercase tracking-wide text-forest">
                      {selectedProduct.sku || "No SKU"}
                    </p>
                    <h2 className="mt-1 text-xl font-semibold text-ink">{selectedProduct.name}</h2>
                    <p className="mt-1 text-xs text-[#78857e]">
                      Status: <span className="font-semibold">{selectedProduct.review_status.replace(/_/g, " ")}</span>
                    </p>
                    {selectedProduct.review_note && (
                      <p className="mt-2 text-xs text-[#934e37]">{selectedProduct.review_note}</p>
                    )}
                  </div>
                  <button className="h-fit text-[10px] font-medium text-[#9b5b47] hover:underline" onClick={() => void deleteProduct()} disabled={busy}>
                    Delete product
                  </button>
                </div>
                <form className="mt-5 grid gap-3 md:grid-cols-2" onSubmit={(event) => void updateProduct(event)}>
                  <input className={inputClass} value={editName} onChange={(event) => setEditName(event.target.value)} placeholder="Product name" required maxLength={200} />
                  <input className={inputClass} value={editSku} onChange={(event) => setEditSku(event.target.value)} placeholder="SKU (optional)" maxLength={100} />
                  <label className="block text-[10px] font-medium text-[#748178] md:col-span-2">
                    Specifications JSON · editing resets human verification
                    <textarea className={`${inputClass} mt-1 font-mono`} value={editSpecifications} onChange={(event) => setEditSpecifications(event.target.value)} rows={7} />
                  </label>
                  <button className="w-fit rounded-lg border border-[#dfe8e1] px-4 py-2 text-xs font-semibold text-forest disabled:opacity-50" type="submit" disabled={busy}>
                    Save product data
                  </button>
                </form>
              </section>

              <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
                <h2 className="text-sm font-semibold text-ink">Source documents</h2>
                <p className="mt-1 text-[11px] leading-5 text-[#87938c]">
                  Link company Vault evidence. Verification requires at least one current verified source.
                </p>
                <form className="mt-3 flex flex-col gap-2 sm:flex-row" onSubmit={(event) => void linkDocument(event)}>
                  <select className={inputClass} value={documentId} onChange={(event) => setDocumentId(event.target.value)} required>
                    <option value="">Select a company document</option>
                    {unlinkedDocuments.map((document) => (
                      <option key={document.id} value={document.id}>{document.filename} · {document.status}</option>
                    ))}
                  </select>
                  <button className="rounded-lg border border-[#dfe8e1] px-4 py-2 text-xs font-semibold text-forest disabled:opacity-50" type="submit" disabled={busy || !documentId}>
                    Link source
                  </button>
                </form>
                {selectedProduct.source_documents.length ? (
                  <div className="mt-4 divide-y divide-[#edf1ee]">
                    {selectedProduct.source_documents.map((document) => (
                      <div key={document.link_id} className="flex flex-col justify-between gap-2 py-3 first:pt-0 sm:flex-row sm:items-center">
                        <div>
                          <p className="text-xs font-medium text-ink">{document.filename}</p>
                          <p className="mt-1 text-[10px] text-[#87938c]">
                            {document.category.replace(/_/g, " ")} · {document.status}
                            {document.expires_on ? ` · expires ${document.expires_on}` : ""}
                            {currentAndVerified(document) ? " · current" : ""}
                          </p>
                        </div>
                        <button className="text-left text-[10px] font-medium text-[#9b5b47] hover:underline sm:text-right" onClick={() => void unlinkDocument(document.document_id)} disabled={busy}>
                          Unlink
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-3 text-xs text-[#87938c]">No source documents linked.</p>
                )}
              </section>

              <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
                <h2 className="text-sm font-semibold text-ink">Human review</h2>
                <p className="mt-1 text-[11px] leading-5 text-[#87938c]">
                  Review specifications against the linked documents before enabling deterministic product comparisons.
                </p>
                {selectedProduct.review_status !== "HUMAN_VERIFIED" && (
                  <button className="mt-3 rounded-lg bg-forest px-4 py-2 text-xs font-semibold text-white disabled:opacity-50" onClick={() => void reviewProduct("HUMAN_VERIFIED")} disabled={busy || !selectedProduct.source_documents.some(currentAndVerified)}>
                    Verify product data
                  </button>
                )}
                {selectedProduct.review_status !== "DISPUTED" && (
                  <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                    <input className={inputClass} value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} placeholder="Reason if disputing product data" maxLength={2000} />
                    <button className="rounded-lg border border-[#e4cfc8] px-4 py-2 text-xs font-semibold text-[#934e37] disabled:opacity-50" onClick={() => void reviewProduct("DISPUTED")} disabled={busy || !reviewNote.trim()}>
                      Mark disputed
                    </button>
                  </div>
                )}
                {!selectedProduct.source_documents.some(currentAndVerified) && (
                  <p className="mt-2 text-[10px] text-[#9b6e35]">
                    Link a current, human-verified company document to enable product verification.
                  </p>
                )}
              </section>
            </div>
          ) : (
            <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-10 text-center">
              <h2 className="text-sm font-semibold text-ink">Select or add a product</h2>
              <p className="mt-2 text-xs text-[#78857e]">Product specifications are private to this company.</p>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
