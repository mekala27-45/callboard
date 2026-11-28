import { useEffect, useState } from "react";

type Health = "checking" | "ok" | "down";

export function App() {
  const [health, setHealth] = useState<Health>("checking");

  useEffect(() => {
    const controller = new AbortController();
    fetch("/healthz", { signal: controller.signal })
      .then((response) => setHealth(response.ok ? "ok" : "down"))
      .catch(() => {
        if (!controller.signal.aborted) setHealth("down");
      });
    return () => controller.abort();
  }, []);

  return (
    <main>
      <h1>Callboard</h1>
      <p>Service: {health}</p>
      <p>Demo data. Fictional agency.</p>
    </main>
  );
}
