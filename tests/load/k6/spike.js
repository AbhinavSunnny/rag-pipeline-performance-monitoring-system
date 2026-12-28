import { buildOptions, healthCheck } from './lib.js';

export const options = buildOptions('spike', 'ramping-arrival-rate', {startRate: 1, timeUnit: "1s", preAllocatedVUs: 2, maxVUs: Number(__ENV.RAG_K6_MAX_VUS || 10), stages: [{ duration: "10s", target: 10 }, { duration: "10s", target: 1 }]});

export default function () {
  healthCheck(__ENV.RAG_BASE_URL || 'http://127.0.0.1:8000');
}
