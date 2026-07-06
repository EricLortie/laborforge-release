# Phase 3: Content Post-Processor - Testing Scenarios & Expected Outcomes

## Overview

This document outlines comprehensive testing scenarios for the Content Post-Processor pipeline implemented in Phase 3. These tests verify that the plugin-based architecture works correctly, maintains backward compatibility, and handles edge cases properly.

---

## Test Categories

1. **Basic Functionality Tests** - Verify all processors work correctly
2. **Priority Order Tests** - Verify processors execute in correct order
3. **Error Isolation Tests** - Verify one processor failure doesn't break others
4. **Context Awareness Tests** - Verify source detection and scratchpad handling
5. **Backward Compatibility Tests** - Verify existing messages still render correctly
6. **Edge Case Tests** - Verify handling of malformed content, streaming issues, etc.
7. **Integration Tests** - Verify end-to-end flow from MessageRenderer to display

---

## 1. Basic Functionality Tests

### Test 1.1: Line Ending Normalization
**Scenario**: Content with mixed line endings (`\r\n`, `\r`, `\n`)

**Input**:
```
First line\r\n
Second line\r
Third line\n
Fourth line
```

**Expected Outcome**:
- All line endings normalized to `\n`
- Content renders correctly with proper paragraph spacing
- No rendering artifacts from mixed line endings

**How to Test**:
1. Send a message with mixed line endings (copy from Windows/Mac/Linux)
2. Verify message displays correctly
3. Check browser console for no errors

---

### Test 1.2: Malformed Markdown Fixer
**Scenario**: Text running into markdown syntax (streaming edge case)

**Input**:
```
This is text# Header
More text|table|content
Even more```code```
```

**Expected Outcome**:
- Spacing added before headers, tables, code blocks
- Renders as:
  ```
  This is text

  # Header
  More text

  |table|content
  Even more

  ```code```
  ```
- No rendering errors

**How to Test**:
1. Send a message where text runs into markdown syntax
2. Verify spacing is added automatically
3. Verify markdown renders correctly

---

### Test 1.3: Paragraph Boundary Normalization
**Scenario**: Single newlines that should be paragraph breaks

**Input**:
```
First sentence.
Second sentence.
Third sentence
Fourth sentence
```

**Expected Outcome**:
- Paragraph breaks added after punctuation
- Paragraph breaks added between sentences (if capitalization detected)
- Renders with proper spacing between paragraphs
- No "wall of text" issue

**How to Test**:
1. Send a message with single newlines between sentences
2. Verify paragraph spacing is correct
3. Verify no whitespace collapse

---

### Test 1.4: Table Conversion
**Scenario**: Markdown table with code blocks inside cells

**Input**:
```
| Header 1 | Header 2 |
|----------|----------|
| Cell 1   | Cell 2   |
| ```code``` | Normal |
```

**Expected Outcome**:
- Table converted to HTML
- Code blocks in cells converted to inline code
- Table renders correctly with proper styling
- No remark-gfm `inTable` errors

**How to Test**:
1. Send a message with a markdown table
2. Verify table renders as HTML (check DOM)
3. Verify code blocks in cells work correctly
4. Check browser console for no errors

---

### Test 1.5: Code Block Isolation
**Scenario**: Code blocks without proper spacing

**Input**:
```
Text before```python
code here
```Text after
```

**Expected Outcome**:
- Spacing added before and after code blocks
- Renders as:
  ```
  Text before

  ```python
  code here
  ```

  Text after
  ```
- Code block syntax highlighting works

**How to Test**:
1. Send a message with code blocks
2. Verify spacing around code blocks
3. Verify syntax highlighting works

---

### Test 1.6: Scratchpad Handler
**Scenario**: Tool returns JSON output

**Input** (source: 'tool'):
```json
{"status": "success", "data": {"count": 42}}
```

**Expected Outcome**:
- JSON formatted nicely in code block:
  ```json
  {
    "status": "success",
    "data": {
      "count": 42
    }
  }
  ```
- Renders with JSON syntax highlighting
- No raw JSON displayed

**How to Test**:
1. Trigger a tool that returns JSON
2. Verify JSON is formatted nicely
3. Verify syntax highlighting works

---

## 2. Priority Order Tests

### Test 2.1: Processor Execution Order
**Scenario**: Content that triggers multiple processors

**Input**:
```
Text# Header\r\n
| Table | Content |
|-------|---------|
| Cell  | ```code``` |
```

**Expected Outcome**:
1. Line endings normalized first (priority 0)
2. Malformed markdown fixed (priority 10)
3. Paragraph boundaries normalized (priority 20)
4. Tables converted (priority 30)
5. Code blocks isolated (priority 40)
6. Scratchpad handled (priority 50)

**How to Test**:
1. Send complex message triggering all processors
2. Verify final output is correct
3. Add console.log to processors to verify order (if needed)

---

## 3. Error Isolation Tests

### Test 3.1: One Processor Fails
**Scenario**: A processor throws an error

**Expected Outcome**:
- Error logged to console: `[ContentPostProcessor] <processor-name> failed: <error>`
- Other processors continue executing
- Content still renders (may be partially processed)
- No crash or blank screen

**How to Test**:
1. Temporarily add `throw new Error('test')` to a processor
2. Send a message
3. Verify error is logged but content still renders
4. Verify other processors still run

---

## 4. Context Awareness Tests

### Test 4.1: Source Detection - User Messages
**Scenario**: User sends a message

**Expected Outcome**:
- `source: 'user'` passed to `processContent()`
- User messages processed normally
- No special tool formatting applied

**How to Test**:
1. Send a message as user
2. Check that `source: 'user'` is passed (add console.log if needed)
3. Verify message renders correctly

---

### Test 4.2: Source Detection - LLM Messages
**Scenario**: Agent responds with markdown

**Expected Outcome**:
- `source: 'llm'` passed to `processContent()`
- All processors run normally
- Paragraph spacing correct

**How to Test**:
1. Send a message to agent
2. Verify agent response has proper formatting
3. Check that `source: 'llm'` is passed

---

### Test 4.3: Source Detection - Tool Results
**Scenario**: Tool returns structured output

**Input**: Message with `metadata.tool_result = true` or JSON content

**Expected Outcome**:
- `source: 'tool'` passed to `processContent()`
- Scratchpad handler formats JSON nicely
- Tool output displays correctly

**How to Test**:
1. Trigger a tool that returns JSON
2. Verify `source: 'tool'` is detected
3. Verify JSON is formatted

---

### Test 4.4: Scratchpad Detection
**Scenario**: Message contains scratchpad markers

**Input**: Message with `metadata.scratchpad = true` or structured JSON

**Expected Outcome**:
- Scratchpad detected in `MessageRenderer`
- `source: 'tool'` passed to `MarkdownRenderer`
- Scratchpad handler processes content

**How to Test**:
1. Create a message with scratchpad metadata
2. Verify scratchpad is detected
3. Verify content is processed correctly

---

## 5. Backward Compatibility Tests

### Test 5.1: Existing Messages Still Render
**Scenario**: Load existing conversation with old message format

**Expected Outcome**:
- All existing messages render correctly
- No visual changes to existing conversations
- No errors in console

**How to Test**:
1. Load an existing conversation
2. Verify all messages display correctly
3. Check browser console for errors

---

### Test 5.2: Default Behavior Preserved
**Scenario**: Message without explicit source or config

**Expected Outcome**:
- Defaults to `source: 'llm'`
- Uses default normalization config (balanced style)
- Renders correctly

**How to Test**:
1. Send a message without explicit props
2. Verify defaults are applied
3. Verify rendering is correct

---

## 6. Edge Case Tests

### Test 6.1: Empty Content
**Scenario**: Empty string or null content

**Input**: `""` or `null`

**Expected Outcome**:
- `processContent()` returns empty string
- `MarkdownRenderer` returns `null` (doesn't render)
- No errors

**How to Test**:
1. Try to render empty content
2. Verify no errors
3. Verify nothing renders

---

### Test 6.2: Very Long Content
**Scenario**: Message with 10,000+ characters

**Expected Outcome**:
- All processors handle long content
- No performance issues
- Renders correctly (may take longer)

**How to Test**:
1. Send a very long message
2. Verify it processes and renders
3. Check performance (should be < 1 second)

---

### Test 6.3: Special Characters
**Scenario**: Content with emojis, unicode, special chars

**Input**: `Hello 👋! 你好! <>&"`

**Expected Outcome**:
- Special characters preserved
- HTML entities escaped correctly
- Renders correctly

**How to Test**:
1. Send message with special characters
2. Verify all characters display correctly
3. Verify HTML is escaped properly

---

### Test 6.4: Nested Code Blocks
**Scenario**: Code blocks inside code blocks

**Input**:
````
```markdown
\`\`\`code\`\`\`
```
````

**Expected Outcome**:
- Nested code blocks handled correctly
- No parsing errors
- Renders correctly

**How to Test**:
1. Send message with nested code blocks
2. Verify rendering is correct
3. Check for parsing errors

---

### Test 6.5: Malformed Tables
**Scenario**: Table with missing separators or cells

**Input**:
```
| Header 1 | Header 2
| Cell 1
```

**Expected Outcome**:
- Table converter handles gracefully
- Either fixes table or passes through
- No errors

**How to Test**:
1. Send malformed table
2. Verify no errors
3. Verify reasonable rendering

---

## 7. Integration Tests

### Test 7.1: End-to-End Flow
**Scenario**: Complete flow from user input to display

**Steps**:
1. User sends message
2. Agent responds with markdown
3. MessageRenderer detects source
4. MarkdownRenderer processes content
5. ContentPostProcessor runs all processors
6. ReactMarkdown renders
7. Display shows formatted content

**Expected Outcome**:
- All steps execute correctly
- Final output is properly formatted
- No errors in console
- Performance is acceptable

**How to Test**:
1. Send a message to agent
2. Verify complete flow works
3. Check console for errors
4. Verify final rendering

---

### Test 7.2: Multiple Messages
**Scenario**: Conversation with multiple messages

**Expected Outcome**:
- Each message processed independently
- No state leakage between messages
- All messages render correctly

**How to Test**:
1. Send multiple messages in conversation
2. Verify each renders correctly
3. Verify no interference between messages

---

### Test 7.3: Streaming Messages
**Scenario**: Message that streams in (if applicable)

**Expected Outcome**:
- Streaming content processed correctly
- No rendering issues during stream
- Final message is correct

**How to Test**:
1. Send message that triggers streaming
2. Verify streaming works
3. Verify final message is correct

---

## 8. Performance Tests

### Test 8.1: Processor Performance
**Scenario**: Measure time for each processor

**Expected Outcome**:
- Each processor completes in < 10ms for typical content
- Total processing time < 50ms for typical content
- No noticeable lag

**How to Test**:
1. Add performance logging to processors
2. Send typical message
3. Measure processing time
4. Verify performance is acceptable

---

### Test 8.2: Large Content Performance
**Scenario**: Very large message (100KB+)

**Expected Outcome**:
- Processing completes in < 500ms
- No browser freezing
- Renders correctly

**How to Test**:
1. Send very large message
2. Measure processing time
3. Verify no freezing
4. Verify rendering

---

## 9. Regression Tests

### Test 9.1: Whitespace Issues Fixed
**Scenario**: Messages that previously had "wall of text" issue

**Expected Outcome**:
- Paragraph spacing is correct
- No whitespace collapse
- Proper line breaks

**How to Test**:
1. Use messages that previously had whitespace issues
2. Verify spacing is now correct
3. Verify no regression

---

### Test 9.2: Tool Call Display Fixed
**Scenario**: Messages with tool calls

**Expected Outcome**:
- Tool calls display correctly
- Tool results format nicely
- No missing tool outputs

**How to Test**:
1. Trigger agent tool calls
2. Verify tool calls display
3. Verify tool results format correctly

---

## Expected Outcomes Summary

### ✅ Success Criteria

1. **All processors execute correctly**
   - Line endings normalized
   - Malformed markdown fixed
   - Paragraph boundaries normalized
   - Tables converted to HTML
   - Code blocks isolated
   - Scratchpad formatted

2. **Error isolation works**
   - One processor failure doesn't break others
   - Errors logged but don't crash app

3. **Context awareness works**
   - Source detection correct (`user`, `llm`, `tool`)
   - Scratchpad detection works
   - Appropriate processing per source

4. **Backward compatibility maintained**
   - Existing messages still render
   - Default behavior preserved
   - No breaking changes

5. **Edge cases handled**
   - Empty content
   - Very long content
   - Special characters
   - Malformed content

6. **Performance acceptable**
   - Processing < 50ms for typical content
   - No noticeable lag
   - No browser freezing

7. **Integration works**
   - End-to-end flow correct
   - Multiple messages work
   - Streaming works (if applicable)

8. **No regressions**
   - Whitespace issues fixed
   - Tool call display fixed
   - Previous bugs don't reappear

---

## Testing Checklist

### Quick Smoke Tests (5 minutes)
- [ ] Send a simple message - verify it renders
- [ ] Send message with code block - verify syntax highlighting
- [ ] Send message with table - verify table renders
- [ ] Check browser console - verify no errors

### Basic Functionality Tests (15 minutes)
- [ ] Test line ending normalization
- [ ] Test malformed markdown fixer
- [ ] Test paragraph boundary normalization
- [ ] Test table conversion
- [ ] Test code block isolation
- [ ] Test scratchpad handler

### Context Awareness Tests (10 minutes)
- [ ] Test user message source detection
- [ ] Test LLM message source detection
- [ ] Test tool result source detection
- [ ] Test scratchpad detection

### Edge Case Tests (15 minutes)
- [ ] Test empty content
- [ ] Test very long content
- [ ] Test special characters
- [ ] Test nested code blocks
- [ ] Test malformed tables

### Integration Tests (10 minutes)
- [ ] Test end-to-end flow
- [ ] Test multiple messages
- [ ] Test existing conversations

### Performance Tests (5 minutes)
- [ ] Test typical message performance
- [ ] Test large content performance

### Regression Tests (10 minutes)
- [ ] Test previously broken whitespace cases
- [ ] Test tool call display
- [ ] Verify no new issues

**Total Testing Time**: ~70 minutes for comprehensive testing

---

## Automated Testing Recommendations

### Unit Tests (Future)
- Test each processor independently
- Test processor registry
- Test error isolation
- Test priority ordering

### Integration Tests (Future)
- Test `processContent()` with various inputs
- Test `MarkdownRenderer` with different sources
- Test `MessageRenderer` scratchpad detection

### E2E Tests (Future)
- Test complete message flow
- Test multiple message types
- Test error scenarios

---

## Known Limitations

1. **No automated tests yet** - All testing is manual
2. **Performance not measured** - Should add performance logging
3. **Error scenarios not fully tested** - Should test more edge cases
4. **Cross-browser testing** - Should test in Chrome, Firefox, Safari

---

## Next Steps After Testing

1. **Fix any issues found** - Address bugs or regressions
2. **Add performance logging** - Measure actual performance
3. **Add automated tests** - Create unit tests for processors
4. **Document findings** - Update documentation with test results

---

**Status**: Ready for testing

All scenarios are defined and ready to execute. Follow the checklist above to verify Phase 3 implementation works correctly.

