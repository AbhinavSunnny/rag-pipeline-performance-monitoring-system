{{- define "rag-platform.labels" -}}
app.kubernetes.io/part-of: rag-pipeline-performance-monitoring
{{- end -}}

{{- define "rag-platform.podSecurityContext" -}}
runAsNonRoot: true
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "rag-platform.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: ["ALL"]
{{- end -}}
