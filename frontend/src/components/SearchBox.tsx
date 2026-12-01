import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { searchSecurities } from "../api";
import type { SecurityRef } from "../api";
import "./SearchBox.css";

interface Props {
  onSelect: (sec: SecurityRef) => void;
  /** Changes when an API key is saved or deleted; re-runs the current search. */
  revision?: number;
}

const DEBOUNCE_MS = 250;

export default function SearchBox({ onSelect, revision = 0 }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SecurityRef[] | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState(-1);
  const seq = useRef(0);

  useEffect(() => {
    const q = query.trim();
    const mine = ++seq.current;
    if (!q) {
      setResults(null);
      setNotice(null);
      setError(null);
      return;
    }
    const timer = setTimeout(() => {
      searchSecurities(q).then(
        (res) => {
          if (mine !== seq.current) return;
          setResults(res.results);
          setNotice(res.notice);
          setError(null);
          setActive(-1);
        },
        (err: unknown) => {
          if (mine !== seq.current) return;
          setResults(null);
          setNotice(null);
          setError(err instanceof Error ? err.message : "검색에 실패했습니다.");
        },
      );
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [query, revision]);

  const reset = () => {
    setQuery("");
    setActive(-1);
  };

  const choose = (sec: SecurityRef) => {
    onSelect(sec);
    reset();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    const n = results?.length ?? 0;
    if (e.key === "Escape") {
      reset();
    } else if (e.key === "ArrowDown" && n > 0) {
      e.preventDefault();
      setActive((a) => (a + 1) % n);
    } else if (e.key === "ArrowUp" && n > 0) {
      e.preventDefault();
      setActive((a) => (a <= 0 ? n - 1 : a - 1));
    } else if (e.key === "Enter" && results && n > 0) {
      // Nothing highlighted: Enter opens the first result.
      e.preventDefault();
      choose(results[active >= 0 && active < n ? active : 0]);
    }
  };

  const show = query.trim() !== "" && (error !== null || results !== null);

  return (
    <div className="search-box">
      <input
        className="search-box__input"
        type="text"
        role="textbox"
        aria-label="종목 검색"
        placeholder="종목 검색: 삼성전자, 005930, AAPL"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={onKeyDown}
        autoComplete="off"
      />
      {show && (
        <div className="search-box__dropdown">
          {error !== null ? (
            <div className="search-box__message search-box__message--error">{error}</div>
          ) : results && results.length > 0 ? (
            <ul className="search-box__list" role="listbox" aria-label="검색 결과">
              {results.map((r, i) => (
                <li
                  key={`${r.market}:${r.code}`}
                  role="option"
                  aria-selected={i === active}
                  className={"search-box__option" + (i === active ? " search-box__option--active" : "")}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => choose(r)}
                  onMouseEnter={() => setActive(i)}
                >
                  {`${r.name} ${r.code} · ${r.market}`}
                </li>
              ))}
            </ul>
          ) : (
            <div className="search-box__message">검색 결과가 없습니다</div>
          )}
          {error === null && notice && <div className="search-box__message search-box__notice">{notice}</div>}
        </div>
      )}
    </div>
  );
}
