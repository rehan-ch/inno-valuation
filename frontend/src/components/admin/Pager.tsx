import { Button } from "@/components/ui/Button";

/** "Page 2 of 5" with previous and next. */
export function Pager({
  page,
  pageSize,
  total,
  onPage,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages === 1) return null;
  return (
    <div className="mt-4 flex items-center justify-between gap-3 text-sm text-neutral-600">
      <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </Button>
      <span className="tabular-nums">
        Page {page} of {pages}
      </span>
      <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next
      </Button>
    </div>
  );
}

/** A search box that searches when submitted, not on every key. */
export function SearchForm({
  label,
  initial,
  onSearch,
}: {
  label: string;
  initial: string;
  onSearch: (q: string) => void;
}) {
  return (
    <form
      role="search"
      className="flex items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        onSearch(String(data.get("q") ?? "").trim());
      }}
    >
      <label className="block">
        <span className="mb-1.5 block text-xs font-medium text-neutral-700">{label}</span>
        <input
          name="q"
          type="search"
          defaultValue={initial}
          maxLength={200}
          className="h-9 w-64 max-w-full rounded-md border border-neutral-300 bg-white px-3 text-sm"
        />
      </label>
      <Button type="submit" variant="secondary" size="sm">
        Search
      </Button>
    </form>
  );
}
