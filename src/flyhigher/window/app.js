// The page's behaviour. `python` is the Api class in gui.py.

const $ = (id) => document.getElementById(id);
const python = new Proxy({}, { get: (_, name) => (...args) => window.pywebview.api[name](...args) });

const FACE_CM = 18;            // a face is roughly this wide
const FACES_RECOGNIZABLE = 3;  // cm per pixel, from the responsible drone usage guide
const USUAL_FOR_MAPS = 4;
const DETAILS = [2, 2.5, 3, 3.5, 4, 5, 6, 7, 8, 10, 12, 15, 20]; // the steps on the scale
const LABELLED = [2, 3, 4, 6, 10, 20];

// The photo on the opening screen, shown as a test strip that gets coarser to the right.
const EXAMPLE = { url: "example.jpg", cm: 2.8, strips: [2.8, 6, 12, 25] };

let files = null;    // what Python found in the chosen folder
let current = 0;     // which image is being previewed
let spot = null;     // where in it we are looking, as shares of its width and height
let height = null;   // flight height, if the user gave one
let original = null; // the close-up, as a canvas
let originalCm = 0;  // ground covered by one of its pixels
let example = null;  // the opening photo, as a canvas

// The photo stays in place; only the panel beside it changes.
function show(id) {
  for (const section of document.querySelectorAll("section")) section.hidden = section.id !== id;
  if (id === "choose") {
    original = null;
    $("no-picture").hidden = true;
  }
  draw();
}

const count = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;

// ---- Step 1: choose ----

async function openSource(source) {
  if (!source || !$("working").hidden) return;
  $("choose-message").textContent = "";
  document.body.style.cursor = "progress";
  try {
    files = await python.examine(source);
  } catch {
    files = null;
  }
  document.body.style.cursor = "";

  const usable = files ? files.ready + files.needHeight : 0;
  if (!usable) {
    show("choose");
    $("choose-message").textContent = files?.refused.length
      ? `Can't use the ${count(files.refused.length, "file")} there. Open GeoTIFF maps or original JPEG drone photos.`
      : "No images found there. Open GeoTIFF maps or original JPEG drone photos.";
    return;
  }

  current = 0;
  height = null;
  $("height").value = "";
  $("summary").textContent = $("summary").title = files.name;
  $("all-photos").checked = false;
  $("all-photos-row").hidden = !files.needHeight || !files.haveHeight;
  $("ask-height").hidden = !files.needHeight;
  $("correct-height").hidden = files.needHeight || !files.haveHeight;
  $("height-question").textContent = files.needHeight
    ? `Flight height for ${count(files.needHeight, "photo")} that ${files.needHeight === 1 ? "doesn't" : "don't"} record it`
    : "Smallest distance between the drone and what is below it, for all photos";
  describeHeight();
  show("adjust");
  updateDetail();
  await showImage();
}

$("pick-folder").onclick = async () => openSource(await python.choose_folder());
$("pick-file").onclick = async () => openSource(await python.choose_file());
document.ondragover = (event) => { event.preventDefault(); document.body.classList.add("dropping"); };
document.ondragleave = (event) => { if (!event.relatedTarget) document.body.classList.remove("dropping"); };
document.addEventListener("drop", () => document.body.classList.remove("dropping"));
for (const button of document.querySelectorAll("[data-restart]")) button.onclick = () => show("choose");

// ---- Step 2: adjust ----

async function showImage() {
  const wanted = current;
  const total = files.ready + files.needHeight;
  $("previous").disabled = current === 0;
  $("next").disabled = current === total - 1;
  try {
    const image = await python.overview(wanted);
    if (wanted !== current) return; // the user has already moved on
    $("overview").querySelector("img").src = image.image;
    $("image-name").textContent = `${wanted + 1}/${total}  ${image.name}`;
    $("image-name").title = image.name;
    spot = { x: image.x, y: image.y };
    await showCloseup();
  } catch {
    noPicture("This image can't be previewed.");
  }
}

async function showCloseup() {
  const marker = $("overview").querySelector("i");
  marker.style.left = `${spot.x * 100}%`;
  marker.style.top = `${spot.y * 100}%`;

  if (current >= files.ready && !height) {
    noPicture("Enter the flight height to preview this photo.");
    return;
  }
  const place = () => `${current} ${spot.x} ${spot.y} ${heights()}`;
  const wanted = place();
  const closeup = await python.closeup(current, spot.x, spot.y, ...heights());
  const picture = await loadImage(closeup.image);
  if (wanted !== place()) return;

  original = canvas(picture.width, picture.height);
  original.getContext("2d").drawImage(picture, 0, 0);
  originalCm = closeup.cm;
  $("no-picture").hidden = true;
  updateDetail();
}

function noPicture(message) {
  original = null;
  $("no-picture").textContent = message;
  $("no-picture").hidden = false;
  updateDetail();
}

const chosenDetail = () => DETAILS[$("detail").value];

function updateDetail() {
  const cm = chosenDetail();
  const face = `A face is about ${count(Math.round(FACE_CM / cm), "pixel")} wide.`;
  const meaning =
    cm < FACES_RECOGNIZABLE ? "It may be recognizable."
    : cm < USUAL_FOR_MAPS ? "Close to the limit."
    : cm <= 10 ? "Fine for most mapping."
    : "Small objects disappear.";
  $("cm").textContent = cm;
  $("verdict").textContent = `${face} ${meaning}`;
  $("altitude").classList.toggle("risky", cm < FACES_RECOGNIZABLE);
  $("detail").setAttribute("aria-valuetext", `${cm} centimetres per pixel`);

  const copies = files ? files.ready + (height ? files.needHeight : 0) : 0;
  $("start").disabled = !copies || !$("height").validity.valid;
  $("start").textContent = `Save ${count(copies, "copy", "copies")}`;
  drawFace(cm);
  draw();
}

function drawScale() {
  const last = DETAILS.length - 1;
  Object.assign($("detail"), { min: 0, max: last, value: DETAILS.indexOf(USUAL_FOR_MAPS) });
  for (const [i, cm] of DETAILS.entries()) {
    const tick = document.createElement("li");
    tick.style.bottom = `${(i / last) * 100}%`;
    if (LABELLED.includes(cm)) tick.dataset.cm = cm;
    $("ticks").append(tick);
  }
  const faces = Object.assign(document.createElement("li"), { className: "faces" });
  faces.style.bottom = 0;
  faces.style.height = `${(DETAILS.indexOf(FACES_RECOGNIZABLE) / last) * 100}%`;
  $("ticks").append(faces);
}

// ---- The photo ----

function draw() {
  const view = $("picture");
  const sharpness = window.devicePixelRatio || 1;
  view.width = view.clientWidth * sharpness;
  view.height = view.clientHeight * sharpness;
  const choosing = !$("choose").hidden;
  $("divider").hidden = choosing || !original;
  $("scale-bar").hidden = !(choosing ? example : original);
  if (choosing && example) drawStrips(view, sharpness);
  else if (!choosing && original) drawComparison(view, sharpness);
}

function drawStrips(view, sharpness) {
  const width = view.width / EXAMPLE.strips.length;
  EXAMPLE.strips.forEach((cm, i) => {
    const place = drawFrom(view, i * width, pixelate(example, cm / EXAMPLE.cm), example);
    if (i) drawLine(view, i * width, sharpness);
    label(view, `${Math.round(cm)} cm per pixel`, i * width + 12 * sharpness, "left", sharpness);
    if (!i) updateScaleBar(place.scale / sharpness / EXAMPLE.cm);
  });
}

function drawComparison(view, sharpness) {
  const line = (view.width * $("divider").value) / 100;
  const place = drawFrom(view, 0, original, original);
  drawFrom(view, line, pixelate(original, chosenDetail() / originalCm), original);
  drawLine(view, line, sharpness);
  label(view, "Original", line - 12 * sharpness, "right", sharpness);
  label(view, "Copy", line + 12 * sharpness, "left", sharpness);
  updateScaleBar(place.scale / sharpness / originalCm);
}

// Fill the view with `image` from `left` onwards, placed as if it were as large as `full`.
function drawFrom(view, left, image, full) {
  const context = view.getContext("2d");
  const scale = Math.max(view.width / full.width, view.height / full.height);
  const width = full.width * scale, tall = full.height * scale;
  context.save();
  context.beginPath();
  context.rect(left, 0, view.width, view.height);
  context.clip();
  context.imageSmoothingEnabled = image === full;
  context.drawImage(image, (view.width - width) / 2, (view.height - tall) / 2, width, tall);
  context.restore();
  return { scale };
}

function drawLine(view, x, sharpness) {
  const context = view.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(x - sharpness, 0, 2 * sharpness, view.height);
}

function label(view, text, x, align, sharpness) {
  const context = view.getContext("2d");
  context.font = `${14 * sharpness}px Bahnschrift, "DIN Alternate", "Segoe UI", system-ui`;
  context.textAlign = align;
  context.lineWidth = 3 * sharpness;
  context.lineJoin = "round";
  context.strokeStyle = "rgba(0, 0, 0, .75)";
  context.fillStyle = "#fff";
  context.strokeText(text, x, 26 * sharpness);
  context.fillText(text, x, 26 * sharpness);
}

function updateScaleBar(screenPixelsPerCm) {
  const metres = [0.5, 1, 2, 5, 10, 20, 50].find((m) => m * 100 * screenPixelsPerCm > 70) || 100;
  $("scale-bar").style.width = `${metres * 100 * screenPixelsPerCm}px`;
  $("scale-bar").firstElementChild.textContent = `${metres} m`;
}

// Average each block of `block` x `block` pixels into one, as the real copies do.
function pixelate(source, block) {
  if (block <= 1) return source;
  const width = Math.max(1, Math.floor(source.width / block));
  const tall = Math.max(1, Math.floor(source.height / block));
  const from = source.getContext("2d").getImageData(0, 0, source.width, source.height).data;
  const sums = new Float64Array(width * tall * 4);
  for (let y = 0; y < source.height; y++) {
    const row = Math.floor((y * tall) / source.height) * width;
    for (let x = 0; x < source.width; x++) {
      const i = (y * source.width + x) * 4;
      const o = (row + Math.floor((x * width) / source.width)) * 4;
      const alpha = from[i + 3] / 255;
      for (let c = 0; c < 3; c++) sums[o + c] += from[i + c] * alpha;
      sums[o + 3] += alpha;
    }
  }
  const result = canvas(width, tall);
  const context = result.getContext("2d");
  const pixels = context.createImageData(width, tall);
  const perBlock = (source.width * source.height) / (width * tall);
  for (let o = 0; o < sums.length; o += 4) {
    const alpha = sums[o + 3];
    for (let c = 0; c < 3; c++) pixels.data[o + c] = alpha ? sums[o + c] / alpha : 0;
    pixels.data[o + 3] = (alpha / perBlock) * 255;
  }
  context.putImageData(pixels, 0, 0);
  return result;
}

function drawFace(cm) {
  const view = $("face");
  const context = view.getContext("2d");
  context.clearRect(0, 0, view.width, view.height);
  context.imageSmoothingEnabled = false;
  context.drawImage(pixelate(face, cm * 10), 0, 0, view.width, view.height);
}

// A drawn face, 10 pixels per centimetre.
const face = canvas(FACE_CM * 10, 230);
{
  const context = face.getContext("2d");
  const shape = (color, draw) => { context.fillStyle = color; context.beginPath(); draw(); context.fill(); };
  shape("#2d1c14", () => context.ellipse(90, 92, 84, 88, 0, 0, 7));
  shape("#b87b56", () => context.ellipse(90, 124, 68, 92, 0, 0, 7));
  shape("#2d1c14", () => context.ellipse(78, 44, 66, 34, -0.2, 0, 7));
  for (const x of [62, 118]) {
    shape("#2d1c14", () => context.roundRect(x - 17, 92, 34, 7, 3));
    shape("#fff", () => context.ellipse(x, 114, 14, 9, 0, 0, 7));
    shape("#2d1c14", () => context.arc(x, 114, 7, 0, 7));
  }
  shape("#9c6040", () => context.ellipse(90, 148, 11, 8, 0, 0, 7));
  shape("#8e2f2f", () => context.ellipse(90, 174, 27, 13, 0, 0, Math.PI));
}

function canvas(width, tall) {
  return Object.assign(document.createElement("canvas"), { width, height: tall });
}

async function loadImage(url) {
  const image = new Image();
  image.src = url;
  await image.decode();
  return image;
}

$("detail").oninput = updateDetail;
$("divider").oninput = draw;
new ResizeObserver(draw).observe($("viewer"));
$("previous").onclick = () => { current--; showImage(); };
$("next").onclick = () => { current++; showImage(); };
$("overview").onclick = (event) => {
  if (!event.detail) return; // pressed with the keyboard: no position to go to
  const box = $("overview").getBoundingClientRect();
  spot = { x: (event.clientX - box.left) / box.width, y: (event.clientY - box.top) / box.height };
  showCloseup().catch(() => noPicture("This place can't be previewed."));
};

// Drones record their height above take-off. Over a hill they are closer to people than that,
// so the user can replace the recorded heights as well as fill in missing ones.
const replacesRecorded = () => !files.needHeight || $("all-photos").checked;

// As Python wants them: the height for all photos, and the one for photos that recorded none.
const heights = () => (replacesRecorded() ? [height, null] : [null, height]);

function describeHeight() {
  $("height-note").textContent =
    height && replacesRecorded() ? `Using ${height} m for all photos, not the height they recorded.`
    : files.needHeight ? "Over uneven ground, enter the smallest distance to the ground."
    : "Leave empty to use the height each photo recorded.";
}

function applyHeight() {
  height = $("height").validity.valid ? Number($("height").value) || null : null;
  describeHeight();
  updateDetail();
  showCloseup().catch(() => noPicture("This image can't be previewed."));
}

$("correct-height").onclick = () => {
  $("correct-height").hidden = true;
  $("ask-height").hidden = false;
  $("height").focus();
};
$("ask-height").onsubmit = (event) => { event.preventDefault(); applyHeight(); };
// Also without pressing Apply, so that Save never ignores a height that was typed.
$("height").onchange = $("all-photos").onchange = applyHeight;

// ---- Step 3: make the copies ----

function setWorking(working) {
  $("controls").disabled = working;
  $("start").hidden = working;
  $("working").hidden = !working;
}

$("start").onclick = async () => {
  $("working-count").textContent = "Starting";
  $("bar").removeAttribute("value");
  $("stop").disabled = false;
  setWorking(true);
  await python.start(chosenDetail(), ...heights());
  watch();
};

$("stop").onclick = () => {
  $("stop").disabled = true;
  $("working-count").textContent = "Finishing the current file";
  python.stop();
};

async function watch() {
  const progress = await python.progress();
  const handled = progress.saved + progress.problems.length;
  if (progress.finished) return finish(progress);
  if (progress.total && !progress.stopped) {
    $("bar").max = progress.total;
    if (handled) $("bar").value = handled;
    $("working-count").textContent = `${handled} of ${count(progress.total, "file")}`;
  }
  setTimeout(watch, 200);
}

function finish({ saved, problems, folder, error, stopped }) {
  setWorking(false);
  $("done-title").textContent =
    error ? "Stopped by an error"
    : saved ? `${count(saved, "copy", "copies")} saved${stopped ? " before you stopped" : ""}`
    : "Nothing saved";
  $("done-where").textContent = error || (saved ? `In ${folder}, next to the original.` : "");
  $("open-output").hidden = $("check").hidden = !saved;

  $("problems").hidden = !problems.length;
  $("problems-title").textContent = `${count(problems.length, "file")} not copied`;
  const reasons = new Map();
  for (const { name, why } of problems) reasons.set(why, [...(reasons.get(why) || []), name]);
  $("problem-list").replaceChildren(...[...reasons].map(([why, names]) => {
    const group = document.createElement("details");
    const title = document.createElement("summary");
    title.textContent = `${count(names.length, "file")}: ${why}`;
    const list = document.createElement("ul");
    list.append(...names.map((name) => Object.assign(document.createElement("li"), { textContent: name })));
    group.append(title, list);
    return group;
  }));
  show("done");
  $("done-title").focus();
}

$("open-output").onclick = () => python.open_output();

drawScale();
show("choose");
loadImage(EXAMPLE.url).then((picture) => {
  example = canvas(picture.width, picture.height);
  example.getContext("2d").drawImage(picture, 0, 0);
  draw();
});
window.addEventListener("pywebviewready", async () => openSource(await python.first_source()));
