import { Link } from "react-router";

import { PageHead } from "../ui/PageHead";

export function NotFoundPage() {
  return (
    <>
      <PageHead title="Nothing here">
        This address does not lead to a page, or it leads to one you cannot open.
      </PageHead>
      <p>
        <Link to="/">Go to the board for today</Link>
      </p>
    </>
  );
}
