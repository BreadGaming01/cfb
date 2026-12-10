package com.chaddifunbank.android.core

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import com.jakewharton.retrofit2.converter.kotlinx.serialization.asConverterFactory
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.Json
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import retrofit2.Response
import retrofit2.Retrofit
import java.text.NumberFormat
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.TimeUnit

object ServerUrl {
    fun normalize(raw: String): String? {
        val trimmed = raw.trim()
        if (trimmed.isEmpty()) return null
        val candidate = if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            trimmed
        } else {
            "http://$trimmed"
        }
        val parsed = candidate.toHttpUrlOrNull() ?: return null
        if (parsed.host.isBlank()) return null
        var path = parsed.encodedPath.trimEnd('/')
        for (suffix in listOf("/api/v1/health", "/api/v1", "/api")) {
            if (path.endsWith(suffix, ignoreCase = true)) {
                path = path.dropLast(suffix.length)
                break
            }
        }
        val clean = parsed.newBuilder()
            .encodedPath(if (path.isBlank()) "/" else "$path/")
            .query(null)
            .fragment(null)
            .build()
            .toString()
        return if (clean.endsWith("/")) clean else "$clean/"
    }

    fun healthUrl(baseUrl: String): String = "${baseUrl.trimEnd('/')}/api/v1/health"

    fun hostHint(rawUrl: String): String? {
        val trimmed = rawUrl.trim()
        if (trimmed.isEmpty()) return null
        val candidate = if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            trimmed
        } else {
            "http://$trimmed"
        }
        val host = candidate.toHttpUrlOrNull()?.host?.lowercase() ?: return null
        return when (host) {
            "0.0.0.0" -> "0.0.0.0 is a server bind address. Use the server's LAN IP, or 10.0.2.2 from the Android emulator."
            "localhost", "127.0.0.1", "::1" -> "localhost points at this phone. Use the server's LAN IP, or 10.0.2.2 from the Android emulator."
            else -> null
        }
    }
}

class ApiException(
    message: String,
    val code: String = "error",
    val status: Int = 0,
) : Exception(message)

class PersistentCookieJar(context: Context) : CookieJar {
    private val prefs = context.getSharedPreferences("cfb_android_cookies", Context.MODE_PRIVATE)

    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        if (cookies.isEmpty()) return
        val key = url.host
        val existing = JSONArray(prefs.getString(key, "[]"))
        val merged = linkedMapOf<String, Cookie>()
        for (index in 0 until existing.length()) {
            Cookie.parse(url, existing.optString(index))?.let { cookie ->
                merged["${cookie.name}:${cookie.path}"] = cookie
            }
        }
        cookies.forEach { cookie -> merged["${cookie.name}:${cookie.path}"] = cookie }
        val array = JSONArray()
        merged.values.filter { it.expiresAt > System.currentTimeMillis() }
            .forEach { array.put(it.toString()) }
        prefs.edit().putString(key, array.toString()).apply()
    }

    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val key = url.host
        val array = JSONArray(prefs.getString(key, "[]"))
        val valid = mutableListOf<Cookie>()
        for (index in 0 until array.length()) {
            val cookie = Cookie.parse(url, array.optString(index)) ?: continue
            if (cookie.expiresAt > System.currentTimeMillis() && cookie.matches(url)) {
                valid.add(cookie)
            }
        }
        return valid
    }

    fun clear() {
        prefs.edit().clear().apply()
    }
}

private val Context.cfbDataStore by preferencesDataStore(name = "cfb_settings")
private val SERVER_URL_KEY = stringPreferencesKey("server_url")

class SettingsStore(private val context: Context) {
    val serverUrl: Flow<String> = context.cfbDataStore.data.map { it[SERVER_URL_KEY] ?: "" }

    suspend fun saveServerUrl(url: String) {
        context.cfbDataStore.edit { it[SERVER_URL_KEY] = url }
    }
}

class ApiClient(context: Context) {
    val json = Json {
        ignoreUnknownKeys = true
        explicitNulls = false
        encodeDefaults = true
    }
    val cookieJar = PersistentCookieJar(context)

    @Volatile
    var baseUrl: String = ""
        private set

    @Volatile
    var csrfToken: String = ""

    private val http = OkHttpClient.Builder()
        .cookieJar(cookieJar)
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .writeTimeout(45, TimeUnit.SECONDS)
        .addInterceptor { chain ->
            val request = chain.request()
            val builder = request.newBuilder()
                .header("Accept", "application/json")
                .header("X-Requested-With", "CFB-Android")
            if (request.method != "GET" && request.method != "HEAD" && csrfToken.isNotBlank()) {
                builder.header("X-CSRF-Token", csrfToken)
            }
            chain.proceed(builder.build())
        }
        .build()

    private var retrofit: Retrofit? = null
    private var cachedService: ApiService? = null
    private var cachedPlatform: PlatformApi? = null

    fun configure(serverUrl: String): Boolean {
        val normalized = ServerUrl.normalize(serverUrl) ?: return false
        if (normalized != baseUrl) {
            baseUrl = normalized
            csrfToken = ""
            cookieJar.clear()
            retrofit = null
            cachedService = null
            cachedPlatform = null
        }
        return true
    }

    fun service(): ApiService {
        check(baseUrl.isNotBlank()) { "Server URL is not configured" }
        cachedService?.let { return it }
        val client = retrofit ?: Retrofit.Builder()
            .baseUrl(baseUrl)
            .client(http)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .also { retrofit = it }
        return client.create(ApiService::class.java).also { cachedService = it }
    }

    fun platformService(): PlatformApi {
        check(baseUrl.isNotBlank()) { "Server URL is not configured" }
        cachedPlatform?.let { return it }
        val client = retrofit ?: Retrofit.Builder()
            .baseUrl(baseUrl)
            .client(http)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
            .also { retrofit = it }
        return client.create(PlatformApi::class.java).also { cachedPlatform = it }
    }

    suspend fun ensureCsrf(): String {
        if (csrfToken.isNotBlank()) return csrfToken
        val response = service().csrf()
        val body = response.body()
        if (!response.isSuccessful || body?.data == null) {
            throw ApiException("Could not establish a secure session", "csrf_failed", response.code())
        }
        csrfToken = body.data.csrfToken
        return csrfToken
    }

    fun validateServer(rawUrl: String): HealthData {
        val normalized = ServerUrl.normalize(rawUrl)
            ?: throw ApiException("Enter a valid server address", "invalid_url")
        ServerUrl.hostHint(rawUrl)?.let { throw ApiException(it, "invalid_host") }
        val request = Request.Builder()
            .url(ServerUrl.healthUrl(normalized))
            .header("Accept", "application/json")
            .get()
            .build()
        http.newCall(request).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw ApiException("Server returned HTTP ${response.code}", "http_error", response.code)
            }
            val envelope = json.decodeFromString<ApiEnvelope<HealthData>>(text)
            val health = envelope.data
            if (!envelope.success || health == null || health.status != "ok") {
                throw ApiException("Server health check failed", "unhealthy")
            }
            return health
        }
    }

    fun clearSession() {
        csrfToken = ""
        cookieJar.clear()
    }
}

object QrParser {
    sealed class Payload {
        data class Payment(val recipientId: Int, val amount: Double, val description: String) : Payload()
        data class Card(val token: String) : Payload()
        data class Account(val accountNumber: String) : Payload()
        data class Upi(val upiId: String, val payeeName: String, val amount: Double,
                       val note: String) : Payload()
        data class Raw(val value: String) : Payload()
    }

    fun parse(raw: String): Payload? {
        val value = raw.trim()
        if (value.isEmpty()) return null
        if (value.startsWith("CFB-PAY:", ignoreCase = true)) {
            val parts = value.split(":", limit = 4)
            val id = parts.getOrNull(1)?.toIntOrNull() ?: return null
            val amount = parts.getOrNull(2)?.toDoubleOrNull() ?: 0.0
            val description = parts.getOrNull(3).orEmpty()
            return Payload.Payment(id, amount, description)
        }
        if (value.startsWith("CFB-CARD:", ignoreCase = true)) {
            return Payload.Card(value.substringAfter(":").trim())
        }
        if (value.startsWith("CFB-ACCOUNT:", ignoreCase = true)) {
            return Payload.Account(value.substringAfter(":").trim())
        }
        if (value.startsWith("upi://", ignoreCase = true)) {
            val query = value.substringAfter('?', "")
            val params = query.split('&').mapNotNull { part ->
                val key = part.substringBefore('=', "")
                if (key.isBlank()) null else key to java.net.URLDecoder.decode(
                    part.substringAfter('=', ""), "UTF-8")
            }.toMap()
            val upiId = params["pa"].orEmpty()
            if (upiId.isBlank()) return Payload.Raw(value)
            return Payload.Upi(
                upiId = upiId,
                payeeName = params["pn"].orEmpty(),
                amount = params["am"]?.toDoubleOrNull() ?: 0.0,
                note = params["tn"].orEmpty(),
            )
        }
        return Payload.Raw(value)
    }
}

fun formatMoney(value: Double?): String {
    val safe = value ?: 0.0
    val format = NumberFormat.getNumberInstance(Locale.US)
    format.minimumFractionDigits = 2
    format.maximumFractionDigits = 2
    return "${format.format(safe)} BRAD"
}

fun formatDate(raw: String?): String {
    if (raw.isNullOrBlank()) return ""
    return try {
        val instant = OffsetDateTime.parse(raw)
        instant.atZoneSameInstant(ZoneId.systemDefault())
            .format(DateTimeFormatter.ofPattern("dd MMM yyyy, h:mm a"))
    } catch (_: Exception) {
        try {
            LocalDateTime.parse(raw)
                .format(DateTimeFormatter.ofPattern("dd MMM yyyy, h:mm a"))
        } catch (_: Exception) {
            raw.take(16).replace("T", " ")
        }
    }
}

fun Response<*>.errorMessage(): String {
    val text = errorBody()?.string()
    if (text.isNullOrBlank()) return "Request failed (HTTP ${code()})"
    return try {
        val envelope = Json { ignoreUnknownKeys = true }
            .decodeFromString<ApiEnvelope<kotlinx.serialization.json.JsonElement>>(text)
        envelope.error?.message ?: "Request failed (HTTP ${code()})"
    } catch (_: Exception) {
        "Request failed (HTTP ${code()})"
    }
}
