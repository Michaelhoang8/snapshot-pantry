// What each habit gets you back. Times are in milliseconds, and `null` means nothing comes back.
// Every combination here was tried on a real PostgreSQL database: see prove.py and proof.json.

export const HABITS = [
  ["nightly", "Make a full copy every night"],
  ["journal", "Also write down every change as it happens"],
  ["twin", "Keep a second database running alongside"],
  ["away", "Take last night’s copy somewhere unplugged"],
  ["tested", "Test each copy as soon as it’s made"],
];
export const DISASTERS = [
  ["disk", "The disk dies"],
  ["delete", "Someone deletes everything by mistake"],
  ["ransom", "A virus scrambles everything that’s plugged in"],
  ["damaged", "The disk dies, and last night’s copy is bad"],
];
const DAY = 864e5;

/** `has` is a set of habits. Returns the moment you get back to, what it came from, and why. */
export function recover(has, disaster, when) {
  const midnight = Math.floor(when / DAY) * DAY,
    nightly = has.has("nightly"),
    back = (to, why) => ({ to, why });
  if (disaster === "ransom") {
    if (nightly && has.has("away")) return back(midnight, "Only the unplugged copy survived. It was made at midnight.");
    if (nightly || has.has("twin")) return back(null, "Every copy was plugged in, so every copy got scrambled.");
  } else {
    if (has.has("twin") && disaster !== "delete") return back(when, "The second database had everything, so it takes over.");
    const spoiled = disaster === "damaged" && !has.has("tested");
    if (nightly && has.has("journal"))
      return back(when, spoiled ? "Last night’s copy won’t open. The one before it does, and every change since then was written down." : disaster === "delete" ? "Start with last night’s copy, then repeat every change up to the moment before the mistake." : "Start with last night’s copy, then repeat every change since.");
    if (nightly && spoiled) return back(midnight - DAY, "Last night’s copy won’t open, and nobody knew. You’re back to the night before.");
    if (nightly) return back(midnight, disaster === "damaged" ? "The bad copy was caught at midnight and made again. It has everything up to then." : "Last night’s copy has everything up to midnight.");
    if (has.has("twin")) return back(null, "The second database copied the mistake right away.");
  }
  if (has.has("journal")) return back(null, "There’s a list of changes, but no copy to start from.");
  if (has.has("away") || has.has("tested")) return back(null, has.has("away") ? "There was no copy to take away." : "There was no copy to test.");
  return back(null, "There was no copy of anything.");
}

/** How many records are from before a moment. `times` is sorted. */
export function before(times, moment) {
  if (moment === null) return 0;
  let lo = 0,
    hi = times.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    times[mid] < moment ? (lo = mid + 1) : (hi = mid);
  }
  return lo;
}
