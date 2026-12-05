import { pdfjs } from "react-pdf";

// Configure the pdf.js worker once using the exact pdfjs-dist bundled with react-pdf.
pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url
).toString();
