import { useCallback } from 'react'


// Debounce function to limit how often a function can be called
export function debounce<T extends (...args: any[]) => any>(
  func: T,
  wait: number
): (...args: Parameters<T>) => void {
  let timeout: ReturnType<typeof setTimeout>;
  
  return (...args: Parameters<T>) => {
    clearTimeout(timeout);
    timeout = setTimeout(() => func(...args), wait);
  };
}

// Hook for debounced form field updates
export function useDebouncedFieldUpdate(
  updateFunction: (field: string, value: any) => void,
  delay: number = 300
) {
  return useCallback(
    debounce((field: string, value: any) => {
      updateFunction(field, value);
    }, delay),
    [updateFunction, delay]
  );
}

// Hook for debounced nested field updates
export function useDebouncedNestedFieldUpdate(
  updateFunction: (path: string[], value: any) => void,
  delay: number = 300
) {
  return useCallback(
    debounce((path: string[], value: any) => {
      updateFunction(path, value);
    }, delay),
    [updateFunction, delay]
  );
}

// Validate form field based on type
export function validateField(value: any, type: string, required: boolean = false): string | null {
  if (required && (!value || value.toString().trim() === '')) {
    return 'This field is required';
  }
  
  if (!value) return null;
  
  switch (type) {
    case 'email':
      const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
      if (!emailRegex.test(value)) {
        return 'Please enter a valid email address';
      }
      break;
    case 'url':
      try {
        new URL(value);
      } catch {
        return 'Please enter a valid URL';
      }
      break;
    case 'number':
      if (isNaN(Number(value))) {
        return 'Please enter a valid number';
      }
      break;
    case 'port':
      const port = Number(value);
      if (isNaN(port) || port < 1 || port > 65535) {
        return 'Port must be between 1 and 65535';
      }
      break;
  }
  
  return null;
}

// Format form data for API submission
export function formatFormData(formData: any): any {
  const formatted: any = {};
  
  Object.keys(formData).forEach(key => {
    const value = formData[key];
    
    if (value === null || value === undefined || value === '') {
      return; // Skip empty values
    }
    
    if (typeof value === 'object' && !Array.isArray(value)) {
      formatted[key] = formatFormData(value);
    } else {
      formatted[key] = value;
    }
  });
  
  return formatted;
}

// Check if form has unsaved changes
export function hasUnsavedChanges(original: any, current: any): boolean {
  if (original === current) return false;
  
  if (typeof original !== typeof current) return true;
  
  if (typeof original !== 'object' || original === null) {
    return original !== current;
  }
  
  if (Array.isArray(original) !== Array.isArray(current)) return true;
  
  const originalKeys = Object.keys(original);
  const currentKeys = Object.keys(current);
  
  if (originalKeys.length !== currentKeys.length) return true;
  
  return originalKeys.some(key => {
    if (!current.hasOwnProperty(key)) return true;
    return hasUnsavedChanges(original[key], current[key]);
  });
} 