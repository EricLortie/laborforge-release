# Dashboard Mapping & Requirements

## 📊 Dashboard Types Overview

LaborForge has **4 distinct dashboard types** with different scopes, users, and requirements:

### **1. System-Wide Superadmin Dashboard** (Ecosystem 1)
- **Scope**: Entire platform across all ecosystems
- **Users**: Superusers only
- **Purpose**: Platform administration and oversight
- **Access**: `/superadmin/dashboard`

### **2. System-Wide Superadmin Analytics** (Ecosystem 1)
- **Scope**: Platform-wide analytics and business intelligence
- **Users**: Superusers only
- **Purpose**: Strategic decision making and platform optimization
- **Access**: `/superadmin/analytics`

### **3. Individual Ecosystem Dashboard**
- **Scope**: Single ecosystem (e.g., LaborForge, Sonder, Hipster Energy Club)
- **Users**: Ecosystem members (users, admins)
- **Purpose**: Ecosystem-specific operations and monitoring
- **Access**: `/ecosystem/{slug}/dashboard`

### **4. Individual Ecosystem Analytics**
- **Scope**: Single ecosystem analytics and insights
- **Users**: Ecosystem members (users, admins)
- **Purpose**: Ecosystem-specific business intelligence
- **Access**: `/ecosystem/{slug}/analytics`

---

## 🏢 System-Wide Superadmin Dashboard

### **Current Status**: ✅ **EXISTS** (`DashboardPage.tsx`)
**Location**: `frontend/src/pages/DashboardPage.tsx`

### **Current Features**:
- ✅ Key metrics cards (agents, conversations, debates, tasks)
- ✅ System status and provider status
- ✅ Logging and performance metrics
- ✅ Recent activity lists (agents, conversations, tasks)
- ✅ Real-time refresh functionality

### **Missing Features**:
- ❌ **Cross-ecosystem aggregation**: Total metrics across all ecosystems
- ❌ **Platform health monitoring**: System-wide health indicators
- ❌ **User management overview**: Platform-wide user statistics
- ❌ **Resource utilization**: Platform-wide resource monitoring
- ❌ **Cost tracking**: Total platform costs across all ecosystems
- ❌ **Performance analytics**: Platform-wide performance metrics

### **Required Additions**:
```typescript
// New metrics for system-wide dashboard
interface SystemWideStats {
  // Cross-ecosystem metrics
  totalEcosystems: number
  activeEcosystems: number
  totalUsers: number
  activeUsers: number
  
  // Platform-wide aggregation
  totalPlatformAgents: number
  totalPlatformConversations: number
  totalPlatformTasks: number
  
  // System health
  platformHealth: 'healthy' | 'warning' | 'error'
  systemUptime: number
  averageResponseTime: number
  
  // Resource utilization
  databaseUsage: number
  storageUsage: number
  apiCallVolume: number
  
  // Cost tracking
  totalPlatformCost: number
  costByEcosystem: Record<string, number>
  costByProvider: Record<string, number>
}
```

---

## 📈 System-Wide Superadmin Analytics

### **Current Status**: ❌ **DOESN'T EXIST**
**Location**: `frontend/src/pages/AnalyticsPage.tsx` (placeholder only)

### **Required Features**:

#### **A. Platform Performance Analytics**
```typescript
// Platform-wide performance metrics
interface PlatformAnalytics {
  // Performance trends
  responseTimeTrends: TimeSeriesData[]
  errorRateTrends: TimeSeriesData[]
  uptimeMetrics: UptimeData[]
  
  // Usage patterns
  userActivityPatterns: UserActivityData[]
  ecosystemUsageComparison: EcosystemUsageData[]
  featureAdoptionRates: FeatureAdoptionData[]
  
  // Cost analysis
  costTrends: CostTrendData[]
  costByEcosystem: CostBreakdownData[]
  costOptimization: CostOptimizationData[]
}
```

#### **B. Business Intelligence**
```typescript
// Strategic insights
interface BusinessIntelligence {
  // User analytics
  userGrowthMetrics: GrowthData[]
  userRetentionRates: RetentionData[]
  userEngagementScores: EngagementData[]
  
  // Ecosystem analytics
  ecosystemPerformance: EcosystemPerformanceData[]
  ecosystemComparison: EcosystemComparisonData[]
  ecosystemHealthScores: HealthScoreData[]
  
  // Revenue/cost analysis
  platformROI: ROIData[]
  costPerUser: CostPerUserData[]
  revenueProjections: RevenueProjectionData[]
}
```

#### **C. System Optimization**
```typescript
// System optimization insights
interface SystemOptimization {
  // Resource optimization
  resourceUtilization: ResourceUtilizationData[]
  capacityPlanning: CapacityPlanningData[]
  scalingRecommendations: ScalingRecommendationData[]
  
  // Performance optimization
  bottleneckAnalysis: BottleneckAnalysisData[]
  optimizationOpportunities: OptimizationOpportunityData[]
  performancePredictions: PerformancePredictionData[]
}
```

---

## 🏠 Individual Ecosystem Dashboard

### **Current Status**: ✅ **EXISTS** (`DashboardPage.tsx`)
**Location**: `frontend/src/pages/DashboardPage.tsx` (same component, different context)

### **Current Features**:
- ✅ Ecosystem-specific metrics (agents, conversations, tasks)
- ✅ Ecosystem health and provider status
- ✅ Recent activity within ecosystem
- ✅ Real-time refresh functionality

### **Missing Features**:
- ❌ **Ecosystem-specific analytics**: Deep insights for the ecosystem
- ❌ **User behavior tracking**: How users interact within the ecosystem
- ❌ **Agent performance**: Detailed agent analytics within ecosystem
- ❌ **Cost tracking**: Ecosystem-specific cost analysis
- ❌ **Workflow analytics**: Process and workflow optimization

### **Required Additions**:
```typescript
// Enhanced ecosystem dashboard
interface EcosystemStats {
  // Ecosystem-specific metrics
  ecosystemAgents: AgentStats[]
  ecosystemConversations: ConversationStats[]
  ecosystemTasks: TaskStats[]
  
  // User behavior
  userEngagement: UserEngagementData[]
  featureUsage: FeatureUsageData[]
  userSatisfaction: SatisfactionData[]
  
  // Agent performance
  agentPerformance: AgentPerformanceData[]
  agentCollaboration: CollaborationData[]
  agentEfficiency: EfficiencyData[]
  
  // Cost analysis
  ecosystemCost: CostData[]
  costByAgent: CostBreakdownData[]
  costOptimization: OptimizationData[]
}
```

---

## 📊 Individual Ecosystem Analytics

### **Current Status**: ❌ **DOESN'T EXIST**
**Location**: `frontend/src/pages/AnalyticsPage.tsx` (placeholder only)

### **Required Features**:

#### **A. Ecosystem Performance Analytics**
```typescript
// Ecosystem-specific performance
interface EcosystemAnalytics {
  // Conversation analytics
  conversationQuality: QualityMetrics[]
  conversationTrends: TrendData[]
  userSatisfaction: SatisfactionMetrics[]
  
  // Agent analytics
  agentPerformance: AgentPerformanceMetrics[]
  agentCollaboration: CollaborationMetrics[]
  agentEfficiency: EfficiencyMetrics[]
  
  // Workflow analytics
  workflowEfficiency: WorkflowMetrics[]
  processOptimization: OptimizationMetrics[]
  automationOpportunities: AutomationData[]
}
```

#### **B. User Behavior Analytics**
```typescript
// User behavior within ecosystem
interface UserBehaviorAnalytics {
  // User engagement
  sessionAnalytics: SessionData[]
  featureAdoption: AdoptionData[]
  userJourney: JourneyData[]
  
  // User satisfaction
  satisfactionScores: SatisfactionScoreData[]
  feedbackAnalysis: FeedbackAnalysisData[]
  improvementAreas: ImprovementAreaData[]
  
  // User productivity
  productivityMetrics: ProductivityData[]
  efficiencyScores: EfficiencyScoreData[]
  optimizationOpportunities: OptimizationData[]
}
```

#### **C. Cost & ROI Analytics**
```typescript
// Cost and ROI analysis
interface CostROIAnalytics {
  // Cost tracking
  costBreakdown: CostBreakdownData[]
  costTrends: CostTrendData[]
  costOptimization: OptimizationData[]
  
  // ROI analysis
  roiMetrics: ROIMetrics[]
  valueGeneration: ValueGenerationData[]
  investmentRecommendations: InvestmentData[]
  
  // Resource utilization
  resourceEfficiency: ResourceEfficiencyData[]
  capacityPlanning: CapacityPlanningData[]
  scalingRecommendations: ScalingData[]
}
```

---

## 🔧 Implementation Requirements

### **1. Database Schema Updates**

#### **A. System-Wide Analytics Tables**
```sql
-- Platform-wide metrics
CREATE TABLE platform_metrics (
    id SERIAL PRIMARY KEY,
    metric_name VARCHAR(100) NOT NULL,
    metric_value FLOAT NOT NULL,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    timestamp TIMESTAMP DEFAULT NOW()
);

-- Cross-ecosystem aggregations
CREATE TABLE ecosystem_aggregations (
    id SERIAL PRIMARY KEY,
    aggregation_type VARCHAR(50) NOT NULL,
    total_users INTEGER NOT NULL,
    total_agents INTEGER NOT NULL,
    total_conversations INTEGER NOT NULL,
    total_cost FLOAT NOT NULL,
    timestamp TIMESTAMP DEFAULT NOW()
);

-- Platform health monitoring
CREATE TABLE platform_health (
    id SERIAL PRIMARY KEY,
    health_score FLOAT NOT NULL,
    uptime_percentage FLOAT NOT NULL,
    average_response_time FLOAT NOT NULL,
    error_rate FLOAT NOT NULL,
    timestamp TIMESTAMP DEFAULT NOW()
);
```

#### **B. Enhanced Ecosystem Analytics**
```sql
-- Ecosystem-specific analytics
CREATE TABLE ecosystem_analytics (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    user_engagement_score FLOAT,
    agent_performance_score FLOAT,
    cost_efficiency_score FLOAT,
    satisfaction_score FLOAT,
    timestamp TIMESTAMP DEFAULT NOW()
);

-- User behavior tracking
CREATE TABLE user_behavior (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    session_duration INTEGER,
    features_used JSONB,
    satisfaction_score FLOAT,
    timestamp TIMESTAMP DEFAULT NOW()
);
```

### **2. API Endpoints**

#### **A. System-Wide Analytics**
```python
# New endpoints in modules/api/analytics.py
@router.get("/platform/metrics")
async def get_platform_metrics():
    """Get platform-wide metrics."""
    pass

@router.get("/platform/health")
async def get_platform_health():
    """Get platform health status."""
    pass

@router.get("/platform/costs")
async def get_platform_costs():
    """Get platform-wide cost analysis."""
    pass

@router.get("/platform/users")
async def get_platform_user_analytics():
    """Get platform-wide user analytics."""
    pass
```

#### **B. Ecosystem Analytics**
```python
# Enhanced ecosystem analytics
@router.get("/ecosystems/{ecosystem_id}/analytics")
async def get_ecosystem_analytics(ecosystem_id: int):
    """Get ecosystem-specific analytics."""
    pass

@router.get("/ecosystems/{ecosystem_id}/user-behavior")
async def get_ecosystem_user_behavior(ecosystem_id: int):
    """Get user behavior within ecosystem."""
    pass

@router.get("/ecosystems/{ecosystem_id}/agent-performance")
async def get_ecosystem_agent_performance(ecosystem_id: int):
    """Get agent performance within ecosystem."""
    pass
```

### **3. Frontend Components**

#### **A. System-Wide Analytics Dashboard**
```typescript
// New component: frontend/src/components/SystemAnalyticsDashboard.tsx
export const SystemAnalyticsDashboard = () => {
  // Platform-wide analytics interface
  // Charts, metrics, insights
  // Real-time updates
  // Export capabilities
};

// New component: frontend/src/components/PlatformHealthMonitor.tsx
export const PlatformHealthMonitor = () => {
  // Real-time platform health
  // System status indicators
  // Alert management
  // Performance monitoring
};
```

#### **B. Ecosystem Analytics Dashboard**
```typescript
// New component: frontend/src/components/EcosystemAnalyticsDashboard.tsx
export const EcosystemAnalyticsDashboard = () => {
  // Ecosystem-specific analytics
  // User behavior insights
  // Agent performance metrics
  // Cost and ROI analysis
};

// New component: frontend/src/components/UserBehaviorAnalytics.tsx
export const UserBehaviorAnalytics = () => {
  // User engagement tracking
  // Feature adoption analysis
  // Satisfaction metrics
  // Productivity insights
};
```

---

## 📋 Implementation Priority

### **Phase 1: System-Wide Analytics** (3-4 weeks)
1. **Platform Metrics Collection**: Implement cross-ecosystem data aggregation
2. **System Health Monitoring**: Real-time platform health tracking
3. **Cost Tracking**: Platform-wide cost analysis
4. **Basic Analytics Dashboard**: Charts and visualizations for superadmins

### **Phase 2: Ecosystem Analytics** (3-4 weeks)
1. **Enhanced Ecosystem Dashboard**: Add analytics to existing dashboard
2. **User Behavior Tracking**: Track user interactions within ecosystems
3. **Agent Performance Analytics**: Detailed agent metrics within ecosystems
4. **Cost Analysis**: Ecosystem-specific cost tracking and optimization

### **Phase 3: Advanced Analytics** (4-5 weeks)
1. **Predictive Analytics**: Usage forecasting and capacity planning
2. **Business Intelligence**: ROI analysis and strategic insights
3. **Optimization Recommendations**: Automated optimization suggestions
4. **Custom Reports**: User-defined analytics and reporting

---

## 🎯 Success Metrics

### **System-Wide Analytics**:
- **Platform Health Score**: Overall system performance
- **Cross-Ecosystem Insights**: Comparative ecosystem analysis
- **Cost Optimization**: Platform-wide cost reduction
- **User Growth**: Platform-wide user acquisition and retention

### **Ecosystem Analytics**:
- **User Engagement**: Session duration and feature usage
- **Agent Performance**: Response quality and efficiency
- **Cost Efficiency**: Cost per user and per conversation
- **Satisfaction Scores**: User and agent satisfaction metrics

---

## 📚 Related Documentation

- [Analytics Implementation Guide](ANALYTICS_IMPLEMENTATION_GUIDE.md)
- [Multi-Agent Interactions Guide](MULTI_AGENT_INTERACTIONS_GUIDE.md)
- [LaborForge Action Plan](../project-management/LABORFORGE_ACTION_PLAN.md)

---

*Last Updated: [Current Date]*
*Next Review: [Next Review Date]* 