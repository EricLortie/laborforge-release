/**
 * Gamepad token grammar for the input-binding system.
 *
 * Tokens are the gamepad analog of the keyboard `keys` grammar: lowercase
 * strings stored in a binding's `gamepad` field. We use the W3C "standard"
 * gamepad mapping (navigator.getGamepads()[i].mapping === 'standard'); other
 * mappings still report buttons/axes by index, so the tokens stay stable.
 */

export type NavDirection = 'up' | 'down' | 'left' | 'right'

/** Standard-mapping button index -> token. */
export const GAMEPAD_BUTTON_TOKENS: Record<number, string> = {
  0: 'button:a',
  1: 'button:b',
  2: 'button:x',
  3: 'button:y',
  4: 'button:lb',
  5: 'button:rb',
  6: 'button:lt',
  7: 'button:rt',
  8: 'button:back',
  9: 'button:start',
  10: 'button:l3',
  11: 'button:r3',
  12: 'button:dpad-up',
  13: 'button:dpad-down',
  14: 'button:dpad-left',
  15: 'button:dpad-right',
  16: 'button:guide',
}

/** D-pad tokens that map to a navigation direction. */
const DPAD_DIRECTIONS: Record<string, NavDirection> = {
  'button:dpad-up': 'up',
  'button:dpad-down': 'down',
  'button:dpad-left': 'left',
  'button:dpad-right': 'right',
}

export function buttonToken(index: number): string | undefined {
  return GAMEPAD_BUTTON_TOKENS[index]
}

export function tokenToDirection(token: string): NavDirection | undefined {
  return DPAD_DIRECTIONS[token]
}

/** A button is "pressed" when its boolean flag is set or analog value crosses the threshold. */
export function isButtonPressed(button: GamepadButton | undefined): boolean {
  if (!button) return false
  return button.pressed || button.value > 0.5
}

/** Stick deadzone — below this magnitude the stick reads as neutral. */
export const STICK_DEADZONE = 0.5

/**
 * Resolve a stick (x, y) to a single dominant direction, or null inside the
 * deadzone. y is down-positive (gamepad convention).
 */
export function stickDirection(x: number, y: number): NavDirection | null {
  if (Math.abs(x) < STICK_DEADZONE && Math.abs(y) < STICK_DEADZONE) return null
  if (Math.abs(x) >= Math.abs(y)) return x > 0 ? 'right' : 'left'
  return y > 0 ? 'down' : 'up'
}

/** Pretty label for a gamepad token (e.g. "button:lb" -> "LB", "button:dpad-up" -> "D-pad ↑"). */
export function gamepadLabel(token: string): string {
  if (!token) return ''
  const t = token.replace(/^button:/, '')
  const map: Record<string, string> = {
    a: 'A',
    b: 'B',
    x: 'X',
    y: 'Y',
    lb: 'LB',
    rb: 'RB',
    lt: 'LT',
    rt: 'RT',
    back: 'Back',
    start: 'Start',
    l3: 'L3',
    r3: 'R3',
    guide: 'Guide',
    'dpad-up': 'D-pad ↑',
    'dpad-down': 'D-pad ↓',
    'dpad-left': 'D-pad ←',
    'dpad-right': 'D-pad →',
  }
  return map[t] ?? token
}
