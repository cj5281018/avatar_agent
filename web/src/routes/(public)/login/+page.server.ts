import { fail, redirect } from '@sveltejs/kit'
import {
    setSessionTokenCookie,
    createSession,
    generateSessionToken,
} from '$lib/server/auth.js'
import { userRepository } from '$lib/server/db/users'
import { SystemFlags } from '$lib/server/system-flags'
import {
    getGoogleAuthConfig,
    getOktaAuthConfig,
    getEntraAuthConfig,
    isPasswordAuthEnabled,
} from '$lib/server/db/auth-providers'
import { loadOktaOAuthService } from '$lib/server/oauth/okta'
import { loadEntraOAuthService } from '$lib/server/oauth/entra'
import { verify } from '@node-rs/argon2'
import { loginCandidates, normalizeLoginIdentifier } from '$lib/utils/login-identifier'
import type { Actions, PageServerLoad } from './$types.js'

export const load: PageServerLoad = async ({ locals, url }) => {
    if (locals.user) {
        throw redirect(302, '/')
    }

    // Check if this is a first-time setup (system not initialized)
    const isInitialized = await SystemFlags.isInitialized()
    if (!isInitialized) {
        // System not initialized, redirect to signup for initial admin creation
        throw redirect(302, '/signup')
    }

    // Check if Google Auth is enabled
    const googleConfig = await getGoogleAuthConfig()
    const googleAuthEnabled = googleConfig?.enabled ?? false

    // Check if Okta SSO is available and enabled
    const oktaConfig = await getOktaAuthConfig()
    const oktaAuthEnabled =
        (oktaConfig?.enabled && (await loadOktaOAuthService()) !== null) ?? false

    // Check if Entra SSO is available and enabled
    const entraConfig = await getEntraAuthConfig()
    const entraAuthEnabled =
        (entraConfig?.enabled && (await loadEntraOAuthService()) !== null) ?? false
    const passwordAuthEnabled = await isPasswordAuthEnabled()

    // Handle OAuth error messages from URL parameters
    const error = url.searchParams.get('error')

    if (error) {
        let errorMessage =
            '登录验证失败，请重试或联系管理员。'

        switch (error) {
            case 'oauth_not_configured':
                errorMessage =
                    '尚未配置单点登录，请联系管理员。'
                break
            case 'oauth_error':
                errorMessage =
                    '登录验证失败，请重试或联系管理员。'
                break
            case 'domain_not_approved':
                errorMessage =
                    '该邮箱域名尚未获准注册，请联系管理员。'
                break
            case 'account_already_linked':
                errorMessage =
                    '该账号已关联其他用户，请联系管理员。'
                break
            case 'email_mismatch':
                errorMessage = '邮箱地址不一致，请联系管理员。'
                break
            case 'rate_limit':
                errorMessage = '登录尝试次数过多，请稍后重试。'
                break
            case 'invalid_redirect':
                errorMessage = '登录未完成，请重新登录。'
                break
            case 'invalid_oauth_response':
                errorMessage = '登录验证失败，请重试。'
                break
            case 'okta_not_available':
                errorMessage = 'Okta 单点登录不可用，请联系管理员。'
                break
            case 'entra_not_available':
                errorMessage =
                    'Microsoft Entra ID 单点登录不可用，请联系管理员。'
                break
            case 'authentication_required':
                errorMessage = '请先登录。'
                break
            case 'session_expired':
                errorMessage = '登录已过期，请重新登录。'
                break
        }

        return {
            error: errorMessage,
            googleAuthEnabled,
            oktaAuthEnabled,
            entraAuthEnabled,
            passwordAuthEnabled,
        }
    }

    // Handle success messages
    const welcome = url.searchParams.get('welcome')
    const linked = url.searchParams.get('linked')

    if (welcome) {
        return {
            success: '欢迎使用 Avatar，账号已创建。',
            googleAuthEnabled,
            oktaAuthEnabled,
            entraAuthEnabled,
            passwordAuthEnabled,
        }
    }

    if (linked) {
        return {
            success: '已关联第三方账号。',
            googleAuthEnabled,
            oktaAuthEnabled,
            entraAuthEnabled,
            passwordAuthEnabled,
        }
    }

    return { googleAuthEnabled, oktaAuthEnabled, entraAuthEnabled, passwordAuthEnabled }
}

export const actions: Actions = {
    default: async ({ request, cookies }) => {
        const passwordEnabled = await isPasswordAuthEnabled()
        if (!passwordEnabled) {
            return fail(403, {
                error: '密码登录已停用，请使用其他登录方式。',
                email: '',
            })
        }

        const formData = await request.formData()
        const rawIdentifier = formData.get('email')
        const password = formData.get('password')

        if (typeof rawIdentifier !== 'string' || typeof password !== 'string') {
            return fail(400, {
                error: '表单数据无效。',
                email: '',
            })
        }

        const email = normalizeLoginIdentifier(rawIdentifier)
        if (!email || !password) {
            return fail(400, {
                error: '请输入用户名和密码。',
                email,
            })
        }

        const candidates = loginCandidates(email)
        if (!candidates.length) {
            return fail(400, {
                error: '请输入有效的用户名或邮箱。',
                email,
            })
        }

        if (password.length < 6 || password.length > 128) {
            return fail(400, {
                error: '密码长度需为 6 到 128 位。',
                email,
            })
        }

        try {
            let foundUser
            for (const candidate of candidates) {
                foundUser = await userRepository.findByEmail(candidate)
                if (foundUser) break
            }

            if (!foundUser) {
                return fail(400, {
                    error: '用户名或密码错误。',
                    email,
                })
            }

            const validPassword = await verify(foundUser.passwordHash, password)
            if (!validPassword) {
                return fail(400, {
                    error: '用户名或密码错误。',
                    email,
                })
            }

            if (!foundUser.isActive) {
                return fail(403, {
                    error: '该账号已被停用，请联系管理员。',
                    email,
                })
            }

            // Create session
            const sessionToken = generateSessionToken()
            const session = await createSession(sessionToken, foundUser.id)

            setSessionTokenCookie(cookies, sessionToken, session.expiresAt)
        } catch (error) {
            console.error('Login error:', error)
            return fail(500, {
                error: '登录暂时失败，请稍后重试。',
                email,
            })
        }

        throw redirect(302, '/')
    },
}
