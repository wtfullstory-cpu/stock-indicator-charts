import { useCallback, useEffect, useState } from "react";
import { getSettings } from "./api";
import type { KeyStatus } from "./api";
import SettingsDialog from "./components/SettingsDialog";
import Welcome, { DISCLAIMER } from "./components/Welcome";
import ChartPanel from "./components/ChartPanel";
import type { PanelState } from "./components/ChartPanel";
import SearchBox from "./components/SearchBox";
import { loadPanels, newPanel, savePanels } from "./panels";
import "./App.css";

const WELCOME_KEY = "welcome:v1";

function welcomeDone(): boolean {
  try {
    return localStorage.getItem(WELCOME_KEY) === "done";
  } catch {
    return false;
  }
}

export default function App() {
  const [panels, setPanels] = useState<PanelState[]>(loadPanels);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [welcomeOpen, setWelcomeOpen] = useState(false);
  const [status, setStatus] = useState<KeyStatus | null>(null);

  useEffect(() => {
    let alive = true;
    getSettings().then(
      (s) => {
        if (!alive) return;
        setStatus(s);
        if (!welcomeDone() && !s.keys.dart.set && !s.keys.alphavantage.set) setWelcomeOpen(true);
      },
      () => {},
    );
    return () => {
      alive = false;
    };
  }, []);

  const closeWelcome = useCallback(() => {
    try {
      localStorage.setItem(WELCOME_KEY, "done");
    } catch {
      // ignore storage failures
    }
    setWelcomeOpen(false);
  }, []);
  const closeSettings = useCallback(() => setSettingsOpen(false), []);

  useEffect(() => {
    savePanels(panels);
  }, [panels]);

  return (
    <div className="app">
      <header className="app__header">
        <h1 className="app__title">주식 지표 차트</h1>
        <SearchBox onSelect={(sec) => setPanels((ps) => [...ps, newPanel(sec)])} />
        <button type="button" className="app__settings" onClick={() => setSettingsOpen(true)}>설정</button>
      </header>
      <main className="app__main">
        {panels.length === 0 ? (
          <p className="app__empty">종목을 검색해 그래프 창을 열어 보세요</p>
        ) : (
          <div className="app__grid">
            {panels.map((panel) => (
              <ChartPanel
                key={panel.id}
                panel={panel}
                onChange={(p) => setPanels((ps) => ps.map((x) => (x.id === p.id ? p : x)))}
                onClose={() => setPanels((ps) => ps.filter((x) => x.id !== panel.id))}
              />
            ))}
          </div>
        )}
      </main>
      <footer className="app__footer">{DISCLAIMER}</footer>
      {settingsOpen && (
        <SettingsDialog
          onClose={closeSettings}
          onShowWelcome={() => {
            setSettingsOpen(false);
            setWelcomeOpen(true);
          }}
        />
      )}
      {welcomeOpen && <Welcome status={status} onStatus={setStatus} onClose={closeWelcome} />}
    </div>
  );
}
