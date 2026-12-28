import { buildOptions, healthCheck } from './lib.js';

export const options = buildOptions('ramp', 'ramping-vus', {stages: [{ duration: "15s", target: Number(__ENV.RAG_K6_VUS || 2) }, { duration: "15s", target: 0 }]});

export default function () {
  healthCheck(__ENV.RAG_BASE_URL || 'http://127.0.0.1:8000');
}
