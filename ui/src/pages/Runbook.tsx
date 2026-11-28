import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { api } from "../api/client";
import type { Runbook } from "../api/types";
import { Markdown } from "../lib/markdown";
import { PageHead } from "../ui/PageHead";
import { ErrorNote, Loading } from "../ui/states";

/** One page per alert rule: what it means, what to check, the fix, how to verify. */
export function RunbookPage() {
  const { key = "" } = useParams();
  const runbook = useQuery({
    queryKey: ["runbook", key],
    queryFn: () => api.get<Runbook>(`/api/runbooks/${key}`),
    staleTime: 5 * 60_000,
  });
  if (runbook.isPending) return <Loading what="the runbook" />;
  if (runbook.isError) {
    return (
      <>
        <PageHead title="Runbook" />
        <ErrorNote error={runbook.error} doing="load the runbook" />
      </>
    );
  }
  return (
    <>
      <PageHead title={runbook.data.title}>
        Runbook <span className="mono">docs/runbooks/{runbook.data.key}.md</span>.{" "}
        <Link to="/alerts">Back to the alerts</Link>
      </PageHead>
      <Markdown source={runbook.data.markdown} skipTitle />
    </>
  );
}
