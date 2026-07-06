import { uploadContent } from '../api/content'
import { UploadFile } from '../components/chat/FileUploadModal'


export interface ChatFileUploadResult {
  success: boolean;
  fileId?: number;
  filename?: string;
  size?: number;
  type?: string;
  contentId?: string;
  processingStatus?: string;
  processingError?: string;
  ragTaskId?: string;
  extractedContent?: string;  // NEW: Full extracted text
  contentPreview?: string;    // NEW: Truncated preview
  error?: string;
}

export class ChatFileService {
  private ecosystemId: number;
  private agentId?: number;
  private conversationId?: number; // Changed to number to match backend

  constructor(ecosystemId: number, agentId?: number, conversationId?: number) {
    this.ecosystemId = ecosystemId;
    this.agentId = agentId;
    this.conversationId = conversationId;
  }

  /**
   * Upload files for chat conversation
   * Files are immediately processed and made available to the agent
   */
  async uploadFiles(files: UploadFile[]): Promise<ChatFileUploadResult[]> {
    const results: ChatFileUploadResult[] = [];

    for (const file of files) {
      try {
        // Create FormData for file upload
        const formData = new FormData();
        formData.append('file', file.originalFile);
        
        if (this.agentId) {
          formData.append('agent_id', this.agentId.toString());
        }
        
        // Add conversation context for chat uploads
        if (this.conversationId) {
          formData.append('conversation_id', this.conversationId.toString());
          console.log(`🔍 CHAT FILE SERVICE: Adding conversation_id ${this.conversationId} to upload`);
          console.log(`🔍 CHAT FILE SERVICE: FormData contents:`, Array.from(formData.entries()));
        } else {
          console.log(`⚠️ CHAT FILE SERVICE: No conversation_id provided - will go to library context`);
        }

        // Upload file using existing content API
        const response = await uploadContent(formData);
        
        // Handle both chat and library responses
        const isSuccess = response.data.success !== false && response.data.id;
        
        if (isSuccess) {
          results.push({
            success: true,
            fileId: response.data.id,
            filename: file.name,
            size: file.size,
            type: file.type,
            contentId: response.data.id.toString(),
            processingStatus: response.data.vector_processing_status || (response.data.extracted_content ? 'not_applicable' : 'pending'),
            processingError: response.data.vector_processing_error,
            ragTaskId: response.data.rag_task_id,
            extractedContent: response.data.extracted_content,  // NEW
            contentPreview: response.data.content_preview       // NEW
          });
        } else {
          results.push({
            success: false,
            filename: file.name,
            error: response.data.error || 'Upload failed'
          });
        }
      } catch (error) {
        results.push({
          success: false,
          filename: file.name,
          error: error instanceof Error ? error.message : 'Upload failed'
        });
      }
    }

    return results;
  }

  /**
   * Get file upload status
   */
  async getFileStatus(contentId: string): Promise<{
    status: 'pending' | 'processing' | 'completed' | 'failed';
    error?: string;
  }> {
    // This would typically call an API to check file processing status
    // For now, return a mock response
    return {
      status: 'completed'
    };
  }

  /**
   * Delete uploaded file
   */
  async deleteFile(contentId: string): Promise<boolean> {
    try {
      // This would call the delete content API
      // For now, return true
      return true;
    } catch (error) {
      console.error('Failed to delete file:', error);
      return false;
    }
  }

  /**
   * Get supported file types for chat
   */
  getSupportedFileTypes(): string[] {
    return [
      'image/*',
      'application/pdf',
      'text/*',
      'audio/*',
      'video/*',
      'application/msword',
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      'application/vnd.ms-excel',
      'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      'application/vnd.ms-powerpoint',
      'application/vnd.openxmlformats-officedocument.presentationml.presentation',
      'application/json',
      'application/xml',
      'text/csv'
    ];
  }

  /**
   * Get maximum file size for chat uploads (50MB)
   */
  getMaxFileSize(): number {
    return 50 * 1024 * 1024; // 50MB
  }

  /**
   * Get maximum number of files per upload
   */
  getMaxFiles(): number {
    return 10;
  }

  /**
   * Validate file before upload
   */
  validateFile(file: File): { valid: boolean; error?: string } {
    // Check file size
    if (file.size > this.getMaxFileSize()) {
      return {
        valid: false,
        error: `File size exceeds ${Math.round(this.getMaxFileSize() / 1024 / 1024)}MB limit`
      };
    }

    // Check file type
    const supportedTypes = this.getSupportedFileTypes();
    const isValidType = supportedTypes.some(type => {
      if (!file.type) return false; // Handle undefined/null file.type
      if (type.endsWith('/*')) {
        return file.type.startsWith(type.slice(0, -1));
      }
      return file.type === type;
    });

    if (!isValidType) {
      return {
        valid: false,
        error: `File type ${file.type} is not supported`
      };
    }

    return { valid: true };
  }
}

export default ChatFileService;
