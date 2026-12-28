const API = "/api/v1";
const ATHLETE = "martavegas02";
const CHART_WEEKS = 26;
const DAYS = {
  Monday: "Lunes", Tuesday: "Martes", Wednesday: "Miércoles", Thursday: "Jueves",
  Friday: "Viernes", Saturday: "Sábado", Sunday: "Domingo",
};
const LEVELS = { beginner: "Principiante", intermediate: "Intermedio", advanced: "Avanzado" };
const INTENSITY = { easy: "🟢", long_easy: "🔵" };
const STATUS = { completed: " · ✅ Completada", skipped: " · ⏭️ Saltada" };

const $ = (id) => document.getElementById(id);
let athlete = null;
let ownerToken = sessionStorage.getItem("ownerToken");
let cache = new Map();

// Crea un elemento. Los textos nunca se interpretan como HTML.
function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (key === "class") element.className = value;
    else if (key === "style") Object.assign(element.style, value);
    else if (key in element) element[key] = value;
    else element.setAttribute(key, value);
  }
  element.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return element;
}

function svg(tag, attributes = {}, ...children) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  element.append(...children);
  return element;
}

// --- Servidor ---
async function api(method, path, body) {
  const file = body instanceof Blob;
  let response;
  try {
    response = await fetch(API + path, {
      method,
      headers: {
        ...(body && { "Content-Type": file ? "application/octet-stream" : "application/json" }),
        ...(ownerToken && { Authorization: `Bearer ${ownerToken}` }),
      },
      body: file ? body : body && JSON.stringify(body),
    });
  } catch {
    throw new Error("No se puede conectar con el servidor. Inténtalo en un minuto.");
  }
  if (response.status === 404) return null;
  const data = await response.json().catch(() => null);
  if (response.ok) return data ?? {};
  if (response.status === 401 && ownerToken) {
    setOwnerToken(null);
    throw new Error("Tu sesión ha caducado. Vuelve a entrar.");
  }
  throw new Error(typeof data?.detail === "string" ? data.detail : `Error del servidor (${response.status})`);
}

async function read(path) {
  if (!cache.has(path)) cache.set(path, await api("GET", path));
  return cache.get(path);
}

function setOwnerToken(token) {
  ownerToken = token;
  if (token) sessionStorage.setItem("ownerToken", token);
  else sessionStorage.removeItem("ownerToken");
  renderOwner();
}

function notify(message, isError = false) {
  $("notice").replaceChildren(h("p", { class: `notice${isError ? " error" : ""}` }, message));
  $("notice").scrollIntoView({ block: "nearest" });
}

// Botón o formulario que cambia datos: evita dobles pulsaciones, avisa y recarga.
async function change(button, success, action) {
  button.disabled = true;
  try {
    const result = await action();
    if (result === null) throw new Error("Ese elemento ya no existe. Recarga la página.");
    cache = new Map();
    await render();
    notify(typeof success === "function" ? success(result) : result.status === "partial" ? result.message : success);
  } catch (error) {
    notify(error.message, true);
  } finally {
    button.disabled = false;
  }
}

const actionButton = (label, success, action, className = "") =>
  h("button", { class: className, type: "button", onclick: (e) => change(e.currentTarget, success, action) }, label);

// --- Formato ---
const number = (value, decimals = 0) =>
  value.toLocaleString("es-ES", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
const km = (meters, decimals = 2) => `${number(meters / 1000, decimals)} km`;
const date = (iso) => iso.slice(0, 10).split("-").reverse().join("/");

function clock(totalSeconds) {
  const seconds = Math.round(totalSeconds);
  const two = (n) => String(n).padStart(2, "0");
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return hours ? `${hours}:${two(minutes)}:${two(seconds % 60)}` : `${minutes}:${two(seconds % 60)}`;
}

const pace = (speed) => (speed ? `${clock(1000 / speed)} /km` : "-");

function addDays(iso, days) {
  const day = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + days);
  return day.toISOString().slice(0, 10);
}

function mondayOf(iso) {
  const weekday = new Date(`${iso.slice(0, 10)}T00:00:00Z`).getUTCDay();
  return addDays(iso, -((weekday + 6) % 7));
}

// --- Piezas ---
const info = (text) => h("p", { class: "info" }, text);

const cards = (items) =>
  h("div", { class: "cards" }, items.map(([label, value, note]) =>
    h("div", { class: "card" },
      h("div", { class: "label" }, label),
      h("div", { class: "value" }, value),
      note && h("div", { class: "note" }, note))));

const speedOrPace = (a) =>
  a.activity_type.toLowerCase() === "run" ? pace(a.average_speed) : `${number((a.average_speed ?? 0) * 3.6, 1)} km/h`;

const table = (headers, rows) =>
  h("div", { class: "table-scroll", tabIndex: 0 },
    h("table", {},
      h("thead", {}, h("tr", {}, headers.map((name) => h("th", { scope: "col" }, name)))),
      h("tbody", {}, rows.map((row) => h("tr", {}, row.map((cell) => h("td", {}, cell)))))));

const activitiesTable = (activities) =>
  table(["Fecha", "Nombre", "Distancia", "Tiempo", "Ritmo"],
    activities.map((a) => [date(a.start_date_local), `${a.private ? "🔒 " : ""}${a.name}`, km(a.distance), clock(a.duration), speedOrPace(a)]));

function weeklyChart(runs) {
  const totals = new Map();
  for (const run of runs) {
    const week = mondayOf(run.start_date_local);
    totals.set(week, (totals.get(week) ?? 0) + run.distance / 1000);
  }
  const last = [...totals.keys()].sort().at(-1);
  const first = [...totals.keys()].sort()[0];
  const weeks = [];
  for (let week = last; week >= first && weeks.length < CHART_WEEKS; week = addDays(week, -7)) weeks.unshift(week);

  const small = matchMedia("(max-width: 800px)").matches;
  const width = small ? 360 : 900;
  const [height, left, bottom, top] = [260, 34, 26, 10];
  const highest = Math.max(...weeks.map((week) => totals.get(week) ?? 0));
  const step = [1, 2, 5, 10, 20, 25, 50, 100].find((s) => highest / s <= 5) ?? 200;
  const ceiling = Math.max(step, Math.ceil(highest / step) * step);
  const y = (value) => top + (height - top - bottom) * (1 - value / ceiling);
  const slot = (width - left) / weeks.length;
  const barWidth = Math.min(24, slot - 2);

  const chart = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "group", "aria-label": "Kilómetros por semana" });
  for (let value = 0; value <= ceiling; value += step) {
    chart.append(svg("line", { class: "grid", x1: left, x2: width, y1: y(value), y2: y(value) }));
    chart.append(svg("text", { x: left - 6, y: y(value) + 4, "text-anchor": "end" }, String(value)));
  }
  const tooltip = h("div", { class: "tooltip", hidden: true });
  const labelEvery = Math.ceil(weeks.length / (small ? 4 : 9));
  weeks.forEach((week, i) => {
    const value = totals.get(week) ?? 0;
    const center = left + slot * (i + 0.5);
    const text = `Semana del ${date(week)}: ${number(value, 1)} km`;
    const x = center - barWidth / 2;
    const barHeight = y(0) - y(value);
    const r = Math.min(4, barHeight, barWidth / 2);
    const bar = svg("path", {
      class: "bar",
      d: `M${x},${y(0)}v${-(barHeight - r)}q0,${-r} ${r},${-r}h${barWidth - 2 * r}q${r},0 ${r},${r}v${barHeight - r}z`,
    });
    const group = svg("g", { tabindex: 0, role: "img", "aria-label": text },
      svg("rect", { class: "hit", x: left + slot * i, y: top, width: slot, height: height - top - bottom }), bar);
    const show = () => {
      tooltip.textContent = text;
      tooltip.hidden = false;
      const box = chart.getBoundingClientRect();
      const half = tooltip.offsetWidth / 2;
      const position = (center / width) * box.width;
      tooltip.style.left = `${16 + Math.min(Math.max(position, half), box.width - half)}px`;
      tooltip.style.top = `${16 + Math.max((y(value) / height) * box.height, 40)}px`;
    };
    const hide = () => { tooltip.hidden = true; };
    for (const event of ["pointerenter", "focus"]) group.addEventListener(event, show);
    for (const event of ["pointerleave", "blur"]) group.addEventListener(event, hide);
    chart.append(group);
    if (i % labelEvery === 0) {
      chart.append(svg("text", { x: center, y: height - 6, "text-anchor": i ? "middle" : "start" }, date(week).slice(0, 5)));
    }
  });
  return h("div", { class: "chart" }, chart, tooltip);
}

// --- Secciones ---
const activitiesPath = () => `/activities/user/${athlete.id}?limit=5000`;

async function dashboard() {
  const runs = (await read(activitiesPath()) ?? []).filter((a) => a.activity_type.toLowerCase() === "run");
  const title = h("h1", {}, "📈 Estadísticas generales");
  if (!runs.length) return [title, info("Todavía no hay carreras para mostrar.")];

  const distance = runs.reduce((sum, a) => sum + a.distance, 0);
  const duration = runs.reduce((sum, a) => sum + a.duration, 0);
  return [
    title,
    cards([
      ["Total carreras", number(runs.length)],
      ["Distancia", km(distance, 1)],
      ["Tiempo", `${number(duration / 3600, 1)} h`],
      ["Ritmo medio", pace(duration ? distance / duration : 0)],
    ]),
    h("h2", {}, "📊 Kilómetros por semana"),
    weeklyChart(runs),
    h("p", { class: "caption" }, `Hasta la última carrera, con un máximo de ${CHART_WEEKS} semanas.`),
    h("h2", {}, "🏁 Últimas carreras"),
    activitiesTable(runs.slice(0, 10)),
  ];
}

async function predictions() {
  const title = h("h1", {}, "🔮 Estimación de tiempos");
  const data = await read(`/planning/predictions/${athlete.id}`);
  if (!data) return [title, info("Hace falta al menos una carrera de más de 1 km para estimar tiempos.")];
  const base = data.based_on_activity;
  return [
    title,
    cards([["5K", "5k"], ["10K", "10k"], ["Media maratón", "half_marathon"], ["Maratón", "marathon"]]
      .map(([name, key]) => [name, data[key].time.replace(/^0/, ""), `${data[key].pace} /km`])),
    h("p", { class: "caption", style: { marginTop: "1rem" } },
      `Calculado a partir de la carrera más rápida: ${km(base.distance)} a ${base.pace} /km, el ${date(base.date)}.`),
  ];
}

async function trainingPlan() {
  const title = h("h1", {}, "📅 Plan de entrenamiento");
  const generate = ownerToken && h("div", { class: "actions", style: { marginBottom: "1rem" } },
    actionButton("✨ Generar plan para la próxima semana", "¡Plan creado!",
      () => api("POST", `/planning/generate-plan/${athlete.id}?intensity_level=auto`), "primary"));
  const plan = await read(`/planning/current-plan/${athlete.id}`);
  if (!plan) return [title, generate, info("Todavía no hay ningún plan creado.")];

  return [
    title,
    generate,
    h("div", { class: "panel" },
      h("div", { class: "title" }, `🚀 Nivel ${LEVELS[plan.intensity_level] ?? plan.intensity_level} · ${number(plan.total_planned_km ?? 0, 1)} km`),
      h("div", { class: "date" }, `Del ${date(plan.week_start)} al ${date(addDays(plan.week_start, 6))}`),
      h("div", {}, `🎯 ${plan.goals || "Constancia"}`)),
    ...plan.sessions.map((s, i) =>
      h("details", { open: i === 0 },
        h("summary", {}, `${INTENSITY[s.intensity] ?? "🔴"} ${DAYS[s.day] ?? s.day} · ${number(s.planned_distance ?? 0, 1)} km${STATUS[s.status] ?? ""}`),
        h("p", {}, s.description),
        h("div", { class: "facts" },
          h("div", {}, "Distancia", h("strong", {}, `${number(s.planned_distance ?? 0, 1)} km`)),
          h("div", {}, "Tiempo", h("strong", {}, `${s.planned_duration} min`)),
          h("div", {}, "Ritmo", h("strong", {}, s.planned_pace))),
        h("p", {}, h("b", {}, "Calentamiento: "), s.warm_up),
        h("p", {}, h("b", {}, "Principal: "), s.main_workout),
        h("p", {}, h("b", {}, "Vuelta a la calma: "), s.cool_down),
        ownerToken && s.status === "pending" && h("div", { class: "actions" },
          actionButton("✅ Completada", "¡Sesión completada!", () => api("POST", `/planning/complete-session/${s.id}`)),
          actionButton("⏭️ Saltar", "Plan reajustado.", () => api("POST", `/planning/skip-day/${s.id}`))))),
  ];
}

async function activityHistory() {
  const title = h("h1", {}, "📋 Historial de actividades");
  // La dueña ve también las ocultas, para poder mostrarlas otra vez
  const activities = await read(ownerToken ? "/activities/?limit=5000" : activitiesPath()) ?? [];
  if (!activities.length) return [title, info("Todavía no hay actividades para mostrar.")];

  const label = (a) => `${a.private ? "🔒 " : ""}${a.name}`;
  const detail = h("div", {});
  const show = (a) => detail.replaceChildren(
    h("div", { class: "panel", style: { marginTop: "1rem" } },
      h("div", { class: "title" }, label(a)), h("div", { class: "date" }, date(a.start_date_local)),
      ownerToken && h("div", { class: "actions" }, actionButton(
        a.private ? "👁️ Mostrar a los visitantes" : "🔒 Ocultar a los visitantes",
        a.private ? "Los visitantes ya pueden verla." : "Los visitantes ya no la ven.",
        () => api("PUT", `/activities/${a.id}`, { private: !a.private })))),
    cards([
      ["Distancia", km(a.distance)],
      ["Tiempo", clock(a.duration)],
      [a.activity_type.toLowerCase() === "run" ? "Ritmo" : "Velocidad", speedOrPace(a)],
      ["Desnivel", a.elevation_gain === null ? "-" : `${number(a.elevation_gain)} m`],
    ]));
  show(activities[0]);
  return [
    title,
    h("label", {}, "🔎 Selecciona una actividad",
      h("select", { onchange: (e) => show(activities[e.target.value]) },
        activities.map((a, i) => h("option", { value: i }, `${date(a.start_date_local)} | ${label(a)}`)))),
    detail,
    h("h2", {}, "📚 Todas"),
    activitiesTable(activities),
  ];
}

function shoeCard(shoe) {
  const used = shoe.distance / 1000;
  const limit = shoe.limit_km || 800;
  const share = Math.min(used / limit, 1);
  const color = share < 0.5 ? "#22c55e" : share < 0.8 ? "#f97316" : "#ef4444";
  const image = shoe.image_url?.startsWith("https://") ? shoe.image_url : "/zapatos.webp";
  return h("div", { class: "shoe" },
    h("img", { src: image, alt: "", loading: "lazy" }),
    h("div", { class: "name" }, shoe.name),
    shoe.description && h("div", {}, shoe.description),
    h("div", {}, h("strong", {}, number(used)), ` de ${number(limit)} km`),
    h("div", { class: "track" }, h("div", { style: { width: `${share * 100}%`, background: color } })),
    ownerToken && !shoe.retired && h("div", { class: "actions" },
      actionButton("+10 km", "Kilómetros actualizados.", () => api("PUT", `/gear/${shoe.id}`, { distance: shoe.distance + 10000 })),
      actionButton("Retirar", "Zapatillas retiradas.", () => api("POST", `/gear/${shoe.id}/retire`))));
}

function shoeForm() {
  const field = (label, name, props = {}) => h("label", {}, label, h("input", { name, ...props }));
  return h("details", {},
    h("summary", {}, "➕ Añadir zapatillas"),
    h("form", {
      class: "form-grid",
      onsubmit: (event) => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(event.target));
        change(event.submitter, "¡Zapatillas añadidas!", () => api("POST", "/gear/", {
          user_id: athlete.id, gear_type: "shoes", name: `${data.brand.trim()} ${data.model.trim()}`,
          brand: data.brand.trim(), model: data.model.trim(), description: data.color.trim() || null,
          distance: Number(data.km) * 1000, limit_km: Number(data.limit), image_url: data.image || null,
        }));
      },
    },
    field("Marca", "brand", { required: true, pattern: ".*\\S.*" }),
    field("Modelo", "model", { required: true, pattern: ".*\\S.*" }),
    field("Km que ya tienen", "km", { type: "number", min: 0, step: "any", value: 0, required: true }),
    field("Límite de km", "limit", { type: "number", min: 100, step: "any", value: 800, required: true }),
    field("Color (opcional)", "color"),
    field("Dirección de la foto (opcional)", "image", { type: "url", pattern: "https://.*", title: "Debe empezar por https://" }),
    h("button", { class: "primary" }, "Guardar")));
}

async function shoes() {
  const all = (await read(`/gear/user/${athlete.id}`) ?? []).filter((g) => g.gear_type === "shoes");
  const group = (title, retired) => {
    const items = all.filter((s) => s.retired === retired);
    return items.length ? [h("h2", {}, title), h("div", { class: "shoes" }, items.map(shoeCard))] : [];
  };
  return [
    h("h1", {}, "👟 Zapatillas"),
    ownerToken && shoeForm(),
    ...(all.length ? [...group("🟢 En uso", false), ...group("📦 Retiradas", true)] : [info("Todavía no hay zapatillas registradas.")]),
  ];
}

const SECTIONS = {
  inicio: ["🏠 Inicio", dashboard],
  predicciones: ["🔮 Predicciones", predictions],
  plan: ["📅 Plan", trainingPlan],
  actividades: ["📋 Actividades", activityHistory],
  zapatillas: ["👟 Zapatillas", shoes],
};

// --- Cargar carreras desde archivos de Strava ---
const STRAVA_CSV = /(^|\/)activities\.csv$/i;

// Saca activities.csv del ZIP sin subir el resto (fotos, mapas...), que puede ocupar mucho.
async function csvFromZip(file) {
  const bytes = async (start, end) => new DataView(await file.slice(start, end).arrayBuffer());
  const broken = () => new Error("No se puede abrir el ZIP. Descomprímelo y elige el archivo activities.csv.");

  const tail = await bytes(Math.max(0, file.size - 65557), file.size);
  let end = tail.byteLength - 22;
  while (end >= 0 && tail.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw broken();
  const listStart = tail.getUint32(end + 16, true);
  const list = await bytes(listStart, listStart + tail.getUint32(end + 12, true));

  for (let at = 0; at + 46 <= list.byteLength && list.getUint32(at, true) === 0x02014b50;) {
    const nameLength = list.getUint16(at + 28, true);
    const name = new TextDecoder().decode(new Uint8Array(list.buffer, at + 46, nameLength));
    if (STRAVA_CSV.test(name)) {
      const method = list.getUint16(at + 10, true);
      const size = list.getUint32(at + 20, true);
      const offset = list.getUint32(at + 42, true);
      const header = await bytes(offset, offset + 30);
      if (header.byteLength < 30 || ![0, 8].includes(method)) throw broken();
      const start = offset + 30 + header.getUint16(26, true) + header.getUint16(28, true);
      const data = file.slice(start, start + size);
      if (method === 0) return data;
      return new Response(data.stream().pipeThrough(new DecompressionStream("deflate-raw"))).blob().catch(() => { throw broken(); });
    }
    at += 46 + nameLength + list.getUint16(at + 30, true) + list.getUint16(at + 32, true);
  }
  throw new Error("El ZIP no contiene activities.csv. Usa el que envía Strava por correo.");
}

async function importFile(file) {
  const zip = /\.zip$/i.test(file.name);
  const content = zip ? await csvFromZip(file) : file;
  const compressed = await new Response(content.stream().pipeThrough(new CompressionStream("gzip"))).blob();
  if (compressed.size > 4_000_000) throw new Error("El archivo es demasiado grande.");
  const query = new URLSearchParams({
    username: athlete?.username ?? ATHLETE,
    filename: zip ? "activities.csv" : file.name,
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "Europe/Madrid",
  });
  return api("POST", `/sync/import?${query}`, compressed);
}

async function importFiles(files) {
  const total = { runs: 0, others: 0, existing: 0, failed: 0, errors: [] };
  for (const file of files) {
    try {
      const result = await importFile(file);
      for (const key of ["runs", "others", "existing", "failed"]) total[key] += result[key];
    } catch (error) {
      total.errors.push(files.length > 1 ? `${file.name}: ${error.message}` : error.message);
      if (!ownerToken) break;
    }
  }
  if (total.errors.length === files.length) throw new Error(total.errors.join(" "));
  athlete = null; // Puede que se acabe de crear
  return total;
}

function importSummary({ runs, others, existing, failed, errors }) {
  return [
    `Carreras nuevas: ${number(runs)}.`,
    others && `Otras actividades nuevas: ${number(others)}.`,
    existing && `Ya estaban: ${number(existing)}.`,
    failed && `No se han podido leer: ${number(failed)}.`,
    ...errors,
  ].filter(Boolean).join(" ");
}

function importForm() {
  return h("details", { open: !athlete },
    h("summary", {}, "📥 Añadir carreras"),
    h("form", {
      onsubmit: (event) => {
        event.preventDefault();
        const files = [...event.target.files.files];
        change(event.submitter, importSummary, () => importFiles(files));
      },
    },
    h("label", {}, "Archivos de Strava (el ZIP completo o carreras sueltas)",
      h("input", { type: "file", name: "files", multiple: true, required: true, accept: ".zip,.csv,.fit,.gpx,.tcx,.gz" })),
    h("p", { class: "caption" }, "Se verán en la web, también las que en Strava sean «Solo tú», porque el archivo no lo indica. Puedes ocultarlas en Actividades."),
    h("button", { class: "primary" }, "Añadir")));
}

// --- Dueña ---
function renderOwner() {
  if (!ownerToken) {
    $("owner").replaceChildren(h("details", {},
      h("summary", {}, "🔑 Soy la dueña"),
      h("form", {
        onsubmit: async (event) => {
          event.preventDefault();
          const button = event.submitter;
          const password = event.target.password.value;
          button.disabled = true;
          try {
            const login = await api("POST", "/auth/owner-login", { password });
            setOwnerToken(login.access_token);
            $("notice").replaceChildren();
            await render();
          } catch (error) {
            notify(error.message, true);
            button.disabled = false;
          }
        },
      },
      h("label", {}, "Contraseña", h("input", { type: "password", name: "password", required: true, autocomplete: "current-password" })),
      h("button", { class: "primary" }, "Entrar"))));
    return;
  }
  $("owner").replaceChildren(
    importForm(),
    h("details", {},
      h("summary", {}, "🔗 Conexión directa (Strava de pago)"),
      h("div", { class: "actions" }, ...stravaButtons())),
    h("button", { type: "button", onclick: () => { setOwnerToken(null); render(); } }, "🚪 Salir"));
}

function stravaButtons() {
  return [
    ...(athlete ? [actionButton("🔄 Sincronizar Strava", "¡Datos actualizados!",
      () => api("POST", `/sync/activities?user_id=${athlete.id}&per_page=200`))] : []),
    h("button", {
      type: "button",
      onclick: async () => {
        try {
          location.href = (await api("GET", "/auth/strava/login")).oauth_url;
        } catch (error) {
          notify(error.message, true);
        }
      },
    }, "Conectar con Strava"),
  ];
}

// --- Pintar la página ---
let latestRender = 0;

async function render() {
  const current = ++latestRender;
  const key = location.hash.slice(1) in SECTIONS ? location.hash.slice(1) : "inicio";
  let content;
  try {
    if (!athlete) {
      athlete = (await api("POST", `/auth/simple-login?username=${ATHLETE}`))?.user ?? null;
      renderOwner();
    }
    if (athlete) {
      $("athlete").textContent = `👤 ${athlete.first_name || athlete.username}`;
      $("nav").replaceChildren(...Object.entries(SECTIONS).map(([id, [label]]) =>
        h("a", { href: `#${id}`, ...(id === key && { "aria-current": "page" }) }, label)));
      content = await SECTIONS[key][1]();
    } else {
      content = [info("Todavía no hay ningún atleta. Si la app es tuya, entra en «Soy la dueña» y añade tus carreras.")];
    }
  } catch (error) {
    content = [
      h("p", { class: "notice error" }, error.message),
      h("button", { type: "button", onclick: render }, "Reintentar"),
    ];
  }
  // Si mientras tanto se ha abierto otra sección, esta respuesta ya no interesa
  if (current === latestRender) $("content").replaceChildren(...content.filter(Boolean));
}

const stravaResult = new URLSearchParams(location.search).get("strava");
if (stravaResult) {
  history.replaceState(null, "", location.pathname);
  if (stravaResult === "ok") notify("Strava conectado. Pulsa «Sincronizar Strava» para traer tus carreras.");
  else {
    const reasons = await api("GET", "/auth/strava/errors").catch(() => null);
    notify(reasons?.[stravaResult] ?? "No se pudo conectar con Strava. Inténtalo de nuevo.", true);
  }
}

addEventListener("hashchange", () => { $("notice").replaceChildren(); render(); });
renderOwner();
render();
