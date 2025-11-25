# Kubernetes Deployment Guide

這份文檔說明如何在 Kubernetes 集群中部署 NeMo Guardrails Server。

## 📋 文件說明

```
k8s/
├── namespace.yaml      # 創建 guardrails 命名空間
├── secret.yaml         # 存儲 API Keys 等敏感信息
├── configmap.yaml      # 掛載配置文件（分離式設計）
├── deployment.yaml     # 應用部署配置
├── service.yaml        # 服務暴露配置
├── kustomization.yaml  # Kustomize 配置文件
└── README.md          # 本文檔
```

## 🚀 快速部署

### 1. 準備工作

確保你有：
- 可用的 Kubernetes 集群
- `kubectl` 命令行工具
- 有效的 OpenAI API Key

### 2. 配置 API Key

**方法 A：修改 secret.yaml 文件**
```bash
# 編碼你的 API Key
echo -n "your-actual-openai-api-key" | base64

# 將結果替換 secret.yaml 中的 openai-api-key 值
```

**方法 B：使用命令行創建 Secret（推薦）**
```bash
kubectl create secret generic guardrails-secrets \
  --from-literal=openai-api-key="your-actual-openai-api-key" \
  --namespace=guardrails
```

### 3. 部署應用

**使用 kubectl：**
```bash
# 按順序部署
kubectl apply -f namespace.yaml
kubectl apply -f configmap.yaml
kubectl apply -f secret.yaml     # 如果使用方法A
kubectl apply -f deployment.yaml
kubectl apply -f service.yaml

# 或者一次性部署
kubectl apply -f .
```

**使用 Kustomize（推薦）：**
```bash
# 使用 kustomize 部署
kubectl apply -k .

# 或使用 kubectl 內建的 kustomize
kubectl kustomize . | kubectl apply -f -
```

## 🔍 驗證部署

### 檢查 Pod 狀態
```bash
kubectl get pods -n guardrails
kubectl describe pod -l app.kubernetes.io/name=guardrails -n guardrails
```

### 檢查服務狀態
```bash
kubectl get svc -n guardrails
kubectl get endpoints -n guardrails
```

### 檢查日誌
```bash
kubectl logs -l app.kubernetes.io/name=guardrails -n guardrails -f
```

### 健康檢查
```bash
# 端口轉發測試
kubectl port-forward svc/guardrails-server 8080:80 -n guardrails

# 在另一個終端測試
curl http://localhost:8080/health
```

## 🌐 服務訪問

### 內部訪問（從集群內）
```yaml
# 服務地址：guardrails-server.guardrails.svc.cluster.local
# 端口：80
```

### 外部訪問

**臨時端口轉發：**
```bash
kubectl port-forward svc/guardrails-server 8080:80 -n guardrails
```

**LoadBalancer（需要雲平台支持）：**
```bash
# 取消註釋 service.yaml 中的 LoadBalancer 部分
kubectl apply -f service.yaml
kubectl get svc guardrails-server-external -n guardrails
```

**NodePort：**
```bash
# 取消註釋 service.yaml 中的 NodePort 部分
kubectl apply -f service.yaml
kubectl get svc guardrails-server-nodeport -n guardrails
```

**Ingress（推薦生產環境）：**
```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: guardrails-ingress
  namespace: guardrails
spec:
  rules:
  - host: guardrails.yourdomain.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: guardrails-server
            port:
              number: 80
```

## ⚙️ 配置管理

### 更新配置文件

**更新 ConfigMap：**
```bash
# 修改本地配置文件後
kubectl apply -f configmap.yaml

# 重啟 Pod 使配置生效
kubectl rollout restart deployment/guardrails-server -n guardrails
```

**動態配置更新：**
```bash
# 直接編輯 ConfigMap
kubectl edit configmap guardrails-input-config -n guardrails
kubectl edit configmap guardrails-output-config -n guardrails

# 重啟部署
kubectl rollout restart deployment/guardrails-server -n guardrails
```

### 更新 API Key
```bash
kubectl patch secret guardrails-secrets -n guardrails \
  -p '{"data":{"openai-api-key":"'$(echo -n "new-api-key" | base64)'"}}'

kubectl rollout restart deployment/guardrails-server -n guardrails
```

### 擴縮容
```bash
# 手動擴縮容
kubectl scale deployment guardrails-server --replicas=3 -n guardrails

# 自動擴縮容（需要 metrics-server）
kubectl autoscale deployment guardrails-server \
  --min=2 --max=10 --cpu-percent=70 -n guardrails
```

## 🐳 自定義鏡像

### 構建鏡像
```bash
# 在項目根目錄
docker build -t your-registry/guardrails-server:v1.0.0 .
docker push your-registry/guardrails-server:v1.0.0
```

### 更新部署
```bash
# 方法 1：修改 kustomization.yaml
# 更新 images 部分，然後：
kubectl apply -k .

# 方法 2：直接更新鏡像
kubectl set image deployment/guardrails-server \
  guardrails-server=your-registry/guardrails-server:v1.0.0 \
  -n guardrails
```

## 🔧 環境配置

### 開發環境
```yaml
# kustomization-dev.yaml
resources:
  - ../base
patchesStrategicMerge:
  - deployment-dev.yaml
images:
  - name: guardrails-server
    newTag: dev
```

### 生產環境
```yaml
# kustomization-prod.yaml
resources:
  - ../base
patchesStrategicMerge:
  - deployment-prod.yaml
replicas:
  - name: guardrails-server
    count: 5
```

## 🚨 故障排除

### 常見問題

**Pod 無法啟動：**
```bash
kubectl describe pod -l app.kubernetes.io/name=guardrails -n guardrails
kubectl logs -l app.kubernetes.io/name=guardrails -n guardrails --previous
```

**配置文件問題：**
```bash
# 檢查 ConfigMap 內容
kubectl get configmap guardrails-input-config -n guardrails -o yaml
kubectl get configmap guardrails-output-config -n guardrails -o yaml

# 檢查掛載情況
kubectl exec -it deployment/guardrails-server -n guardrails -- ls -la /app/configs/
```

**API Key 問題：**
```bash
# 檢查 Secret
kubectl get secret guardrails-secrets -n guardrails -o yaml
echo "encoded-value" | base64 -d  # 解碼檢查

# 檢查環境變量
kubectl exec -it deployment/guardrails-server -n guardrails -- env | grep OPENAI
```

**網路問題：**
```bash
# 檢查服務端點
kubectl get endpoints guardrails-server -n guardrails

# 測試服務連線
kubectl run test-pod --rm -it --image=curlimages/curl -- \
  curl http://guardrails-server.guardrails.svc.cluster.local/health
```

### 清理部署
```bash
# 刪除所有資源
kubectl delete -f .

# 或使用 kustomize
kubectl delete -k .

# 刪除命名空間（會刪除所有內容）
kubectl delete namespace guardrails
```

## 📊 監控和日誌

### Prometheus 監控
```yaml
# 在 deployment.yaml 中已配置
annotations:
  prometheus.io/scrape: "true"
  prometheus.io/port: "8000"
  prometheus.io/path: "/metrics"
```

### 日誌收集
```bash
# 使用 kubectl
kubectl logs -l app.kubernetes.io/name=guardrails -n guardrails -f

# 使用 stern（需要安裝）
stern guardrails -n guardrails
```

## 🔐 安全最佳實踐

1. **使用 Secret 管理敏感信息**
2. **啟用 RBAC**
3. **使用非 root 用戶運行**
4. **定期更新鏡像**
5. **設置資源限制**
6. **使用網路策略**

```yaml
# 網路策略範例
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: guardrails-netpol
  namespace: guardrails
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: guardrails
  policyTypes:
  - Ingress
  - Egress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          name: litellm
    ports:
    - protocol: TCP
      port: 8000
```

---

**需要幫助？** 請查看項目的 GitHub Issues 或聯繫維護者。
