import http from 'k6/http';
import { check, sleep } from 'k6';

export function buildOptions(scenarioName, executor, extra = {}) {
  const p95 = __ENV.RAG_K6_P95_MS;
  const thresholds = p95 ? { http_req_duration: [`p(95)<${p95}`] } : {};
  return {
    scenarios: { [scenarioName]: Object.assign({ executor }, extra) },
    thresholds,
  };
}

export function healthCheck(baseUrl) {
  const response = http.get(`${baseUrl}/health`);
  check(response, { 'health status is 200': (r) => r.status === 200 });
  sleep(1);
}
