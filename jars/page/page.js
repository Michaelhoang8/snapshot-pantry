const $ = (id) => document.getElementById(id),
  DAYMS = 864e5,
  START = Date.UTC(2026, 9, 1),
  STEP = 18e5;
// Each record's time is stored as the gap since the one before it, in seconds.
let sum = 0;
const times = DATA.map((gap) => START + (sum += gap) * 1000),
  days = Array.from({ length: 31 }, (_, i) => before(times, START + (i + 1) * DAYMS) - before(times, START + i * DAYMS)),
  tallest = Math.max(...days);
const JAMS = ["#b3195a", "#ef8415", "#6f8f14", "#3f3d9e", "#7d2a63"];
let has = new Set(["twin"]),
  disaster = "delete",
  when = Date.UTC(2026, 9, 17, 15, 30);
const say = (n) => n.toLocaleString("en-US");

$("habits").innerHTML = HABITS.map(([id, text]) => `<button data-h="${id}"><span>${text}</span><span><i></i><em style="font-style:normal"></em></span></button>`).join("");
$("disasters").innerHTML = DISASTERS.map(([id, text]) => `<button data-d="${id}"><span>${text}</span><b></b></button>`).join("");
for (const b of $("habits").children)
  b.onclick = () => {
    has.has(b.dataset.h) ? has.delete(b.dataset.h) : has.add(b.dataset.h);
    draw();
  };
for (const b of $("disasters").children) b.onclick = () => ((disaster = b.dataset.d), draw());
$("time").min = 96;
$("time").max = 31 * 48 - 1;
$("time").value = (when - START) / STEP;
$("time").oninput = () => ((when = START + $("time").value * STEP), draw());

const jar = (i) => `<svg class="jar" viewBox="0 0 64 92" data-i="${i}"><defs><clipPath id="c${i}"><path d="M9 20h46c5 3 6 7 6 12v44c0 8-4 12-12 12H15C7 88 3 84 3 76V32c0-5 1-9 6-12z"/></clipPath></defs>
<g clip-path="url(#c${i})"><rect x="0" y="18" width="64" height="72" fill="#fff8ec"/><rect class="jam gone" x="0" y="24" width="64" height="64" fill="url(#stripes)"/><rect class="jam kept" x="0" y="24" width="64" height="64" fill="${JAMS[Math.floor((i + 3) / 7) % 5]}"/></g>
<path d="M9 20h46c5 3 6 7 6 12v44c0 8-4 12-12 12H15C7 88 3 84 3 76V32c0-5 1-9 6-12z" fill="none" stroke="#14284b" stroke-width="3"/>
<rect class="lid" x="7" y="6" width="50" height="14" rx="4" fill="#2f6fb5" stroke="#14284b" stroke-width="3"/>
<rect x="15" y="47" width="34" height="26" rx="5" fill="#fff" stroke="#14284b" stroke-width="2.5"/><text x="32" y="67">${i + 1}</text></svg>`;
function shelves() {
  const each = innerWidth <= 760 ? 7 : 16,
    out = [];
  for (let i = 0; i < 31; i += each) out.push(`<div class="shelf">${Array.from({ length: Math.min(each, 31 - i) }, (_, k) => jar(i + k)).join("")}</div>`);
  $("cupboard").dataset.each = each;
  $("cupboard").innerHTML = `<svg width="0" height="0" style="position:absolute"><pattern id="stripes" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="9" height="9" fill="#fff"/><rect width="4.5" height="9" fill="#c4123f"/></pattern></svg>` + out.join("");
}

function draw() {
  const there = before(times, when);
  for (const b of $("habits").children) {
    const yes = has.has(b.dataset.h);
    b.setAttribute("aria-pressed", yes);
    b.querySelector("em").textContent = yes ? "Yes" : "No";
  }
  for (const b of $("disasters").children) {
    const lost = there - before(times, recover(has, b.dataset.d, when).to),
      out = b.querySelector("b");
    b.setAttribute("aria-pressed", b.dataset.d === disaster);
    out.textContent = !lost ? "Lose nothing" : lost === there ? "Lose everything" : `Lose ${say(lost)}`;
    out.className = lost ? "" : "fine";
  }
  const { to, why } = recover(has, disaster, when),
    back = before(times, to),
    lost = there - back,
    date = new Date(when);
  $("date").textContent = `${date.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: "UTC" })}, ${date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" }).toLowerCase()}`;
  $("result").className = "result" + (lost ? " bad" : "");
  $("result").innerHTML = `<strong>${lost ? (back ? say(back) : "None") : `All ${say(back)}`}</strong><div><p>${lost ? `of ${say(there)} earthquakes come back. ${say(lost)} ${lost === 1 ? "is" : "are"} gone${to === null ? "" : `, everything since midnight${to < Math.floor(when / DAYMS) * DAYMS ? " the night before last" : ""}`}.` : "earthquakes come back. Nothing’s gone."}</p><p>${why}</p></div>`;
  for (const svg of $("cupboard").querySelectorAll(".jar")) {
    const i = +svg.dataset.i,
      from = START + i * DAYMS,
      until = Math.min(when, from + DAYMS),
      had = until > from ? before(times, until) - before(times, from) : 0,
      kept = to === null || to <= from ? 0 : before(times, Math.min(to, until)) - before(times, from);
    svg.querySelector(".kept").style.transform = `scaleY(${kept / tallest})`;
    svg.querySelector(".gone").style.transform = `scaleY(${had / tallest})`;
    svg.style.opacity = had ? 1 : 0.38;
    svg.querySelector(".lid").setAttribute("fill", had && !kept ? "#fff" : "#2f6fb5");
  }
  $("cupboard").setAttribute("aria-label", `31 jars, one for each day of October. ${say(back)} of ${say(there)} earthquakes come back.`);
}
addEventListener("resize", () => {
  if (+$("cupboard").dataset.each !== (innerWidth <= 760 ? 7 : 16)) (shelves(), draw());
});
shelves();
draw();
