# Architecture Documentation

## 📚 **Purpose**

This directory contains comprehensive documentation of LaborForge's system architecture, including core concepts, database schema, module design, API structure, and frontend architecture.

## 🎯 **Start Here: Core Concepts** ⭐

**NEW**: Essential foundational systems that every developer should understand.

### **[Core Concepts](core-concepts/)** - Critical System Fundamentals

**Featured Documentation**:
- **[Dynamic Prompt Construction](core-concepts/DYNAMIC_PROMPT_CONSTRUCTION.md)** ⭐ **MUST READ**
  - How agent prompts are assembled dynamically
  - Cascading configuration (System → Ecosystem → Agent)
  - Modality awareness (text, voice, video)
  - Token budget management and optimization
  - Memory injection and tool descriptions
  - **Every agent interaction uses this system**

**Why Start Here?**
Core concepts are foundational systems used across the entire platform. Understanding them is essential for:
- Debugging agent behavior
- Customizing agent capabilities
- Optimizing token usage and costs
- Extending system functionality

---

## 📋 **Documentation**

### **System Architecture**
- **[ARCHITECTURE.md](ARCHITECTURE.md)** - High-level system architecture overview and design principles
- **[DATABASE_SCHEMA.md](DATABASE_SCHEMA.md)** - Complete database schema documentation and relationships
- **[MODULES_DOCUMENTATION.md](MODULES_DOCUMENTATION.md)** - Backend module architecture and design
- **[CONVERSATION_FLOW_ANALYSIS.md](CONVERSATION_FLOW_ANALYSIS.md)** - Comprehensive conversation flow and data flow analysis

### **API & Frontend**
- **[API_DOCUMENTATION.md](API_DOCUMENTATION.md)** - API endpoints, authentication, and integration guide
- **[FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md)** - Frontend architecture, components, and design patterns

## 🎯 **Use Cases**

### **For Architects & Engineers**
- ✅ **Start with**: [Core Concepts](core-concepts/) - Foundational systems
- Understand system design and architecture decisions
- Review database schema and relationships
- Plan system modifications and extensions

### **For Developers**
- ✅ **Start with**: [Dynamic Prompt Construction](core-concepts/DYNAMIC_PROMPT_CONSTRUCTION.md)
- Learn module structure and dependencies
- Understand API design and usage
- Review frontend component architecture

### **For DevOps**
- Plan deployment architecture
- Understand system dependencies
- Configure monitoring and scaling

## 🔗 **Related Documentation**

- **[../development/](../development/)** - Development setup and build processes
- **[../installer/](../installer/)** - Installation and deployment architecture
- **[../testing-roadmap/](../testing-roadmap/)** - Testing system architecture
- **[../features/](../features/)** - Feature-specific architecture details

## 📝 **Maintenance**

This documentation should be updated when:
- System architecture changes
- New modules are added
- Database schema is modified
- API endpoints are added or changed
- Frontend architecture evolves
- **New foundational systems are implemented** (add to [core-concepts/](core-concepts/)) 