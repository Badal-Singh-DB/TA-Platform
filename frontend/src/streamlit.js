import { Streamlit } from "streamlit-component-lib";

const MAX_DOCUMENT_BYTES = 8 * 1024 * 1024;
let pending;
let queue = Promise.resolve();

const ready = new Promise(resolve => {
  Streamlit.events.addEventListener(Streamlit.RENDER_EVENT, ({ detail }) => {
    Streamlit.setFrameHeight(window.innerHeight);
    resolve();
    const reply = detail.args.reply;
    if (pending && reply?.id === pending.id) pending.complete(reply);
  });
  Streamlit.setComponentReady();
});

function within(promise, timeout, message) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(message)), timeout);
  });
  return Promise.race([promise, deadline]).finally(() => clearTimeout(timer));
}

async function readAttachment(body) {
  const file = body.get("file");
  if (!(file instanceof File)) throw new Error("Choose a document to attach.");
  if (file.size > MAX_DOCUMENT_BYTES) throw new Error("Attachments may be up to 8 MB.");
  const data = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(new Error("The document could not be read."));
    reader.readAsDataURL(file);
  });
  return { filename: file.name, data };
}

export function requestFromStreamlit(path, options) {
  const task = queue.then(async () => {
    await within(ready, 20000, "Streamlit did not connect to the workspace. Refresh the page.");
    const id = crypto.randomUUID();
    const attachment = options.body instanceof FormData;
    const upload = attachment ? await readAttachment(options.body) : null;
    const result = new Promise(complete => {
      pending = { id, complete };
      Streamlit.setComponentValue({
        id, path, method: options.method ?? "GET", body: attachment ? null : options.body ?? null, upload,
      });
    });
    try {
      const { status, payload } = await within(result, 180000, "The workspace request timed out.");
      if (options.binary && status < 400) {
        const bytes = Uint8Array.from(atob(payload.data), character => character.charCodeAt(0));
        return new Response(bytes, { status });
      }
      return new Response(status === 204 ? null : JSON.stringify(payload), { status });
    } finally {
      pending = null;
    }
  });
  queue = task.catch(() => undefined);
  return task;
}
