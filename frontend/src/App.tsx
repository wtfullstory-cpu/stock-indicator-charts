import { useEffect, useState } from "react";
import ChartPanel from "./components/ChartPanel";
import type { PanelState } from "./components/ChartPanel";
import SearchBox from "./components/SearchBox";
import { loadPanels, newPanel, savePanels } from "./panels";
import "./App.css";

export default function App() {
  const [panels, setPanels] = useState<PanelState[]>(loadPanels);

  useEffect(() => {
    savePanels(panels);
  }, [panels]);

  return (
    <div className="app">
      <header className="app__header">
        <h1 className="app__title">주식 지표 차트</h1>
        <SearchBox onSelect={(sec) => setPanels((ps) => [...ps, newPanel(sec)])} />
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
    </div>
  );
}
