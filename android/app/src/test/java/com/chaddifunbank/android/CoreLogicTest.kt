package com.chaddifunbank.android

import com.chaddifunbank.android.core.ApiEnvelope
import com.chaddifunbank.android.core.AuthData
import com.chaddifunbank.android.core.QrParser
import com.chaddifunbank.android.core.ServerUrl
import com.chaddifunbank.android.core.formatMoney
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CoreLogicTest {
    @Test
    fun serverUrlAddsSchemeAndTrailingSlash() {
        assertEquals("http://192.168.1.20:12000/", ServerUrl.normalize("192.168.1.20:12000"))
        assertEquals("https://bank.example.com/", ServerUrl.normalize("https://bank.example.com"))
    }

    @Test
    fun serverUrlKeepsBasePath() {
        assertEquals("https://example.com/cfb/", ServerUrl.normalize("https://example.com/cfb"))
    }

    @Test
    fun serverUrlStripsCopiedApiPaths() {
        assertEquals("http://10.0.2.2:12000/", ServerUrl.normalize("http://10.0.2.2:12000/api/v1"))
        assertEquals("http://10.0.2.2:12000/", ServerUrl.normalize("http://10.0.2.2:12000/api/v1/health"))
        assertEquals("https://example.com/cfb/", ServerUrl.normalize("https://example.com/cfb/api"))
    }

    @Test
    fun serverUrlExplainsUnreachableHosts() {
        assertNotNull(ServerUrl.hostHint("http://0.0.0.0:12000"))
        assertNotNull(ServerUrl.hostHint("http://localhost:12000"))
        assertNull(ServerUrl.hostHint("http://192.168.1.20:12000"))
    }

    @Test
    fun serverUrlRejectsBlank() {
        assertNull(ServerUrl.normalize("   "))
        assertNull(ServerUrl.normalize("not a url"))
    }

    @Test
    fun qrParserReadsPaymentPayload() {
        val payload = QrParser.parse("CFB-PAY:42:12.50:Coffee") as QrParser.Payload.Payment
        assertEquals(42, payload.recipientId)
        assertEquals(12.5, payload.amount, 0.001)
        assertEquals("Coffee", payload.description)
    }

    @Test
    fun qrParserReadsUpiPayload() {
        val payload = QrParser.parse(
            "upi://pay?pa=42@cfb&pn=CFB%20Merchant&am=12.50&tn=Coffee"
        ) as QrParser.Payload.Upi
        assertEquals("42@cfb", payload.upiId)
        assertEquals("CFB Merchant", payload.payeeName)
        assertEquals(12.5, payload.amount, 0.001)
        assertEquals("Coffee", payload.note)
    }

    @Test
    fun qrParserReadsCardAndAccount() {
        assertTrue(QrParser.parse("CFB-CARD:token-1") is QrParser.Payload.Card)
        assertTrue(QrParser.parse("CFB-ACCOUNT:1234567890") is QrParser.Payload.Account)
        assertTrue(QrParser.parse("anything") is QrParser.Payload.Raw)
    }

    @Test
    fun moneyUsesBrad() {
        assertEquals("1,234.50 BRAD", formatMoney(1234.5))
        assertEquals("0.00 BRAD", formatMoney(null))
    }

    @Test
    fun envelopeParsesUnknownFieldsAndError() {
        val json = Json { ignoreUnknownKeys = true }
        val success = json.decodeFromString<ApiEnvelope<AuthData>>(
            """{"success":true,"data":{"user":{"id":1,"username":"alice"},"csrf_token":"t"},"extra":1}"""
        )
        assertTrue(success.success)
        assertEquals("alice", success.data?.user?.username)
        val failure = json.decodeFromString<ApiEnvelope<AuthData>>(
            """{"success":false,"error":{"code":"bad","message":"Nope"}}"""
        )
        assertEquals("Nope", failure.error?.message)
        assertNotNull(failure.error)
    }
}
