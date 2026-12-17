import { useState } from "react"
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs"

// Spike version (renamed from ResearchPanel): renders props only, as React text children.
export default function SpikePanel() {
  const [clicks, setClicks] = useState(0)
  const items = props.items || []
  const tabs = props.tabs || []
  return (
    <div className="rp-root" style={{ padding: "8px" }}>
      <div className="rp-box">
        <b>Update counter: {props.counter}</b> (key: {props.label})
        <div>Local click counter (React state, K1 side check): {clicks}</div>
        <button className="rp-btn" onClick={() => setClicks(clicks + 1)}>
          Local click +1
        </button>
      </div>

      <div className="border-4 border-blue-500 p-2 my-2 rounded">
        If this box has a blue border, Tailwind works (K2).
      </div>
      <div className="rp-themed">
        If this box has a border in the theme border color and a tinted background, custom.css
        rp- rules with theme variables work (K2).
      </div>

      <Tabs defaultValue={tabs.length ? tabs[0] : "none"}>
        <TabsList>
          {tabs.map((t) => (
            <TabsTrigger key={t} value={t}>
              {t}
            </TabsTrigger>
          ))}
        </TabsList>
        {tabs.map((t) => (
          <TabsContent key={t} value={t}>
            <div>Content of tab {t}. Select tab "Tab 3", scroll the list, then run the update.</div>
            <div className="rp-scroll">
              {items.map((it, i) => (
                <div key={i} className="rp-row">
                  {t}: {it}
                </div>
              ))}
            </div>
          </TabsContent>
        ))}
      </Tabs>
    </div>
  )
}
