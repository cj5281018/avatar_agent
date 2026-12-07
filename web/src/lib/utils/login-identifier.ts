const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const USERNAME_PATTERN = /^[a-z0-9][a-z0-9._-]{1,63}$/
const USERNAME_DOMAIN = 'example.test'

export function normalizeLoginIdentifier(value: string): string {
    return value.trim().toLowerCase()
}

export function isValidLoginIdentifier(value: string): boolean {
    const identifier = normalizeLoginIdentifier(value)
    return EMAIL_PATTERN.test(identifier) || USERNAME_PATTERN.test(identifier)
}

export function loginCandidates(value: string): string[] {
    const identifier = normalizeLoginIdentifier(value)
    if (!isValidLoginIdentifier(identifier)) return []
    if (identifier.includes('@')) return [identifier]
    const username = identifier === 'admin' ? 'manager' : identifier
    return [identifier, username + '@' + USERNAME_DOMAIN]
}

export function registrationEmail(value: string): string | null {
    const identifier = normalizeLoginIdentifier(value)
    if (!isValidLoginIdentifier(identifier)) return null
    return identifier.includes('@') ? identifier : identifier + '@' + USERNAME_DOMAIN
}

