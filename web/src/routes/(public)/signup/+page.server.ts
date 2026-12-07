import { fail, redirect } from '@sveltejs/kit'
import { hash } from '@node-rs/argon2'
import { ulid } from 'ulid'
import { generateSessionToken, createSession, setSessionTokenCookie } from '$lib/server/auth.js'
import { DomainService } from '$lib/server/domains.js'
import { userRepository } from '$lib/server/db/users'
import { SystemFlags } from '$lib/server/system-flags'
import { isPasswordAuthEnabled } from '$lib/server/db/auth-providers'
import { normalizeLoginIdentifier, registrationEmail } from '$lib/utils/login-identifier'
import type { Actions, PageServerLoad } from './$types.js'

export const load: PageServerLoad = async ({ locals }) => {
    if (locals.user) {
        throw redirect(302, '/')
    }

    // Check if this is first-time setup
    const isInitialized = await SystemFlags.isInitialized()
    const isFirstUser = !isInitialized

    if (!isFirstUser) {
        const passwordEnabled = await isPasswordAuthEnabled()
        if (!passwordEnabled) {
            throw redirect(302, '/login')
        }
    }

    return {
        isFirstUser,
    }
}

export const actions: Actions = {
    default: async ({ request, cookies }) => {
        const isInitialized = await SystemFlags.isInitialized()
        if (isInitialized) {
            const passwordEnabled = await isPasswordAuthEnabled()
            if (!passwordEnabled) {
                return fail(403, {
                    error: '密码注册已停用。',
                    email: '',
                })
            }
        }

        const formData = await request.formData()
        const rawIdentifier = formData.get('email')
        const password = formData.get('password')
        const confirmPassword = formData.get('confirmPassword')

        if (typeof rawIdentifier !== 'string' || typeof password !== 'string' || typeof confirmPassword !== 'string') {
            return fail(400, { error: '表单数据无效。', email: '' })
        }

        const email = normalizeLoginIdentifier(rawIdentifier)
        if (!email || !password || !confirmPassword) {
            return fail(400, { error: '请填写用户名、密码和确认密码。', email })
        }

        const storedEmail = registrationEmail(email)
        if (!storedEmail) {
            return fail(400, { error: '请输入有效的用户名或邮箱。', email })
        }

        if (password.length < 8 || password.length > 128) {
            return fail(400, { error: '密码长度需为 8 到 128 个字符。', email })
        }

        if (password !== confirmPassword) {
            return fail(400, { error: '两次输入的密码不一致。', email })
        }

        const isFirstUser = !isInitialized

        try {
            // Check if email already exists
            const emailExists = await userRepository.emailExists(storedEmail)
            if (emailExists) {
                return fail(400, {
                    error: '该用户名或邮箱已注册。',
                    email,
                })
            }

            // Hash password
            const passwordHash = await hash(password, {
                memoryCost: 65536,
                timeCost: 3,
                outputLen: 32,
                parallelism: 1,
            })

            // Extract domain from email
            const domain = DomainService.extractDomainFromEmail(storedEmail)

            // Create user
            const newUserId = ulid()
            await userRepository.create({
                id: newUserId,
                email: storedEmail,
                passwordHash,
                role: isFirstUser ? 'admin' : 'user',
                authMethod: 'password',
                domain,
                isActive: true,
                createdAt: new Date(),
            })

            // If this is the first user (admin), auto-approve their domain and mark system as initialized
            if (isFirstUser && domain) {
                await DomainService.autoApproveDomainForAdmin(newUserId)
                await SystemFlags.markAsInitialized()
            }

            // Create session and log the user in
            const sessionToken = generateSessionToken()
            const session = await createSession(sessionToken, newUserId)
            setSessionTokenCookie(cookies, sessionToken, session.expiresAt)
        } catch (error) {
            console.error('Registration error:', error)
            return fail(500, {
                error: '注册暂时失败，请稍后重试。',
                email,
            })
        }

        // Redirect based on whether this was the first user
        if (isFirstUser) {
            // Redirect first admin to integrations page to set up data sources
            throw redirect(302, '/admin/settings')
        } else {
            // Redirect regular users to home page
            throw redirect(302, '/')
        }
    },
}
