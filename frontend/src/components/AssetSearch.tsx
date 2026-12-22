import * as React from "react";
import { useNavigate } from "react-router-dom";
import { Search } from "lucide-react";
import { useAssetSearch } from "@/api/hooks";
import { ASSET_CLASS_SINGULAR } from "@/lib/labels";
import { cn } from "@/lib/utils";
import { AssetMark } from "./domain";

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  return !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
}

/** Search box that opens the asset's analysis. `header`: compact, in the top bar, focused with "/" or Ctrl+K. */
export function AssetSearch({ variant = "hero", autoFocus }: { variant?: "hero" | "header"; autoFocus?: boolean }) {
  const navigate = useNavigate();
  const input = React.useRef<HTMLInputElement>(null);
  const listId = React.useId();
  const [q, setQ] = React.useState("");
  const [open, setOpen] = React.useState(false);
  const [active, setActive] = React.useState(0);
  const search = useAssetSearch(q.trim(), open && q.trim().length > 0);
  const results = q.trim() ? (search.data ?? []) : [];
  const header = variant === "header";

  React.useEffect(() => {
    if (!header) return;
    const onKey = (e: KeyboardEvent) => {
      const shortcut = (e.key === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !isTyping(e.target));
      if (shortcut) {
        e.preventDefault();
        input.current?.focus();
        input.current?.select();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [header]);

  const go = (ticker: string) => {
    navigate(`/analise/${ticker.toUpperCase()}`);
    setQ("");
    setOpen(false);
    if (header) input.current?.blur();
  };

  return (
    <div className={cn("relative", header ? "w-full" : "w-full max-w-xl")}>
      <Search
        className={cn(
          "pointer-events-none absolute top-1/2 -translate-y-1/2 text-muted",
          header ? "left-2.5 size-4" : "left-3.5 size-5",
        )}
      />
      <input
        ref={input}
        role="combobox"
        aria-expanded={open && results.length > 0}
        aria-controls={listId}
        aria-label="Pesquisar ativo"
        autoFocus={autoFocus}
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
          setActive(0);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((a) => Math.min(a + 1, results.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter") {
            const pick = results[active]?.ticker ?? q.trim();
            if (pick) go(pick);
          } else if (e.key === "Escape") {
            setOpen(false);
            if (header) input.current?.blur();
          }
        }}
        placeholder={header ? "Pesquisar ativo" : "Pesquisar ação da B3, ex.: WEGE3 ou Itaú"}
        className={cn(
          "w-full border border-line-strong bg-surface placeholder:text-muted focus-visible:border-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink/10",
          header ? "peer h-9 rounded-md pl-8 pr-9 text-base" : "h-12 rounded-lg pl-11 pr-4 text-lg",
        )}
      />
      {header && (
        <kbd
          aria-hidden
          className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded-sm border border-line px-1.5 text-xs leading-5 text-muted peer-focus:hidden"
        >
          /
        </kbd>
      )}
      {open && results.length > 0 && (
        <ul
          id={listId}
          role="listbox"
          className={cn(
            "absolute z-50 mt-1.5 rounded-lg border border-line bg-surface p-1 shadow-[0_12px_32px_-12px_rgb(0_0_0/0.3)]",
            header ? "right-0 w-[26rem] max-w-[calc(100vw-2rem)]" : "w-full",
          )}
        >
          {results.map((r, i) => (
            <li
              key={r.ticker}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault();
                go(r.ticker);
              }}
              onMouseEnter={() => setActive(i)}
              className={cn("flex cursor-default items-center gap-3 rounded-md px-2.5 py-2", i === active && "bg-sunken")}
            >
              <AssetMark ticker={r.ticker} assetClass={r.asset_class} className="size-7" />
              <span className="font-semibold">{r.ticker}</span>
              <span className="truncate text-ink-2">{r.name}</span>
              <span className="ml-auto shrink-0 text-sm text-muted">{ASSET_CLASS_SINGULAR[r.asset_class]}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
