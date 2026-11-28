import { Lamp, STATUS_LAMP } from "./Lamp";

/** The four lamps, once per page, so a shape can be looked up without hovering. */
export function LampKey() {
  return (
    <ul className="lampkey" aria-label="What the lamps mean">
      <li>
        <Lamp kind={STATUS_LAMP.verified} /> matches its controlling source
      </li>
      <li>
        <Lamp kind={STATUS_LAMP.unverified} /> not checked yet, or still settling
      </li>
      <li>
        <Lamp kind={STATUS_LAMP.mismatch} /> checked, and it does not add up
      </li>
      <li>
        <Lamp kind={STATUS_LAMP.stale} /> the last pull is too old
      </li>
    </ul>
  );
}
