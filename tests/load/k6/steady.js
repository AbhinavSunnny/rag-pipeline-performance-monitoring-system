import { buildOptions, healthCheck } from './lib.js';

export const options = buildOptions('steady', 'constant-vus', {vus: Number(__ENV.RAG_K6_VUS || 2), duration: __ENV.RAG_K6_DURATION || "30s"});

export default function () {
  healthCheck(__ENV.RAG_BASE_URL || 'http://127.0.0.1:8000');
}
