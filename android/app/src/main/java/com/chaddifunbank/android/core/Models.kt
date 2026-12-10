package com.chaddifunbank.android.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

@Serializable
data class ApiEnvelope<T>(
    val success: Boolean = false,
    val data: T? = null,
    val error: ApiError? = null,
    val meta: Meta? = null,
    @SerialName("request_id") val requestId: String? = null,
)

@Serializable
data class ApiError(
    val code: String = "error",
    val message: String = "Something went wrong",
)

@Serializable
data class Meta(
    val page: Int = 1,
    @SerialName("per_page") val perPage: Int = 0,
    val total: Int = 0,
    val pages: Int = 1,
    @SerialName("has_more") val hasMore: Boolean = false,
    val unread: Int = 0,
    val period: String? = null,
)

@Serializable
data class HealthData(
    val status: String = "ok",
    val database: String = "ok",
    val users: Int = 0,
    @SerialName("api_version") val apiVersion: String = "1.0",
    @SerialName("server_time") val serverTime: String? = null,
    val authentication: String? = null,
)

@Serializable
data class UserDto(
    val id: Int = 0,
    val username: String = "",
    @SerialName("full_name") val fullName: String = "",
    @SerialName("account_number") val accountNumber: String = "",
    @SerialName("cif_number") val cifNumber: String = "",
    @SerialName("ifsc_code") val ifscCode: String = "",
    val balance: Double = 0.0,
    @SerialName("is_admin") val isAdmin: Boolean = false,
    val permissions: List<String> = emptyList(),
    @SerialName("account_type") val accountType: String = "standard",
    @SerialName("account_category") val accountCategory: String = "retail",
    @SerialName("account_status") val accountStatus: String = "active",
    @SerialName("is_frozen") val isFrozen: Boolean = false,
    @SerialName("profile_photo_url") val profilePhotoUrl: String? = null,
    val email: String? = null,
    val dob: String? = null,
    val phone: String? = null,
    val address: String? = null,
    @SerialName("must_change_password") val mustChangePassword: Boolean = false,
)

@Serializable
data class AuthData(
    val user: UserDto,
    @SerialName("csrf_token") val csrfToken: String = "",
    @SerialName("api_version") val apiVersion: String = "1.0",
)

@Serializable
data class CsrfData(@SerialName("csrf_token") val csrfToken: String = "")

@Serializable
data class AccountDto(
    val id: Int = 0,
    @SerialName("account_number") val accountNumber: String = "",
    @SerialName("cif_number") val cifNumber: String = "",
    @SerialName("ifsc_code") val ifscCode: String = "",
    val balance: Double = 0.0,
    @SerialName("account_type") val accountType: String = "standard",
    @SerialName("account_category") val accountCategory: String = "retail",
    val status: String = "active",
    @SerialName("created_at") val createdAt: String? = null,
)

@Serializable
data class DashboardStats(
    @SerialName("total_credit") val totalCredit: Double = 0.0,
    @SerialName("total_debit") val totalDebit: Double = 0.0,
    @SerialName("transaction_count") val transactionCount: Int = 0,
    @SerialName("card_count") val cardCount: Int = 0,
)

@Serializable
data class DashboardData(
    val user: UserDto,
    val account: AccountDto,
    val cards: List<CardDto> = emptyList(),
    @SerialName("recent_transactions") val recentTransactions: List<TransactionDto> = emptyList(),
    @SerialName("unread_notices") val unreadNotices: Int = 0,
    val stats: DashboardStats = DashboardStats(),
    val admin: AdminSummaryDto? = null,
)

@Serializable
data class TransactionDto(
    val id: Int = 0,
    val reference: String? = null,
    val type: String = "debit",
    val amount: Double = 0.0,
    val balance: Double = 0.0,
    val description: String = "",
    val timestamp: String? = null,
    @SerialName("timestamp_ist") val timestampIst: String? = null,
    val category: String? = null,
    @SerialName("payment_method") val paymentMethod: String? = null,
    val status: String = "completed",
    @SerialName("card_number") val cardNumber: String? = null,
    @SerialName("card_type") val cardType: String? = null,
)

@Serializable
data class CardDto(
    val id: Int = 0,
    val type: String = "debit",
    @SerialName("card_number") val cardNumber: String = "",
    val last4: String = "",
    @SerialName("holder_name") val holderName: String? = null,
    val expiry: String? = null,
    val status: String = "active",
    @SerialName("is_active") val isActive: Boolean = false,
    @SerialName("pin_set") val pinSet: Boolean = true,
    val balance: Double? = null,
    @SerialName("daily_limit") val dailyLimit: Double? = null,
    @SerialName("per_transaction_limit") val perTransactionLimit: Double? = null,
    @SerialName("credit_limit") val creditLimit: Double? = null,
    @SerialName("available_credit") val availableCredit: Double? = null,
    @SerialName("outstanding_balance") val outstandingBalance: Double? = null,
    @SerialName("interest_rate") val interestRate: Double? = null,
    @SerialName("minimum_payment") val minimumPayment: Double? = null,
    @SerialName("due_date") val dueDate: String? = null,
    val pin: String? = null,
    @SerialName("qr_payload") val qrPayload: String? = null,
)

@Serializable
data class CardEnvelope(val card: CardDto)

@Serializable
data class CardRequestDto(
    val id: Int = 0,
    @SerialName("card_type") val cardType: String = "",
    val status: String = "pending",
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("admin_notes") val adminNotes: String? = null,
)

@Serializable
data class CardRequestEnvelope(val request: CardRequestDto)

@Serializable
data class NoticeDto(
    val id: Int = 0,
    val title: String = "",
    val content: String = "",
    @SerialName("is_read") val isRead: Boolean = false,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("created_at_ist") val createdAtIst: String? = null,
)

@Serializable
data class NoticeEnvelope(val notice: NoticeDto)

@Serializable
data class MessageDto(
    val id: Int = 0,
    @SerialName("sender_id") val senderId: Int = 0,
    @SerialName("receiver_id") val receiverId: Int = 0,
    val content: String = "",
    @SerialName("is_read") val isRead: Boolean = false,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("created_at_ist") val createdAtIst: String? = null,
)

@Serializable
data class ConversationDto(
    val user: UserDto? = null,
    @SerialName("last_message") val lastMessage: MessageDto? = null,
    @SerialName("unread_count") val unreadCount: Int = 0,
    @SerialName("created_at") val createdAt: String? = null,
)

@Serializable
data class MessagesData(
    @SerialName("other_user") val otherUser: UserDto? = null,
    val messages: List<MessageDto> = emptyList(),
)

@Serializable
data class MessageEnvelope(val message: MessageDto)

@Serializable
data class AdminSummaryDto(
    val users: Int = 0,
    @SerialName("active_users") val activeUsers: Int = 0,
    @SerialName("frozen_users") val frozenUsers: Int = 0,
    @SerialName("total_balance") val totalBalance: Double = 0.0,
    val transactions: Int = 0,
    @SerialName("transaction_volume") val transactionVolume: Double = 0.0,
    @SerialName("pending_card_requests") val pendingCardRequests: Int = 0,
    @SerialName("pending_loan_applications") val pendingLoanApplications: Int = 0,
    @SerialName("pending_reports") val pendingReports: Int = 0,
    @SerialName("hidden_money_entries") val hiddenMoneyEntries: Int = 0,
    @SerialName("hidden_money_total") val hiddenMoneyTotal: Double = 0.0,
)

@Serializable
data class AdminUserEnvelope(val user: UserDto)

@Serializable
data class DeveloperTokenDto(
    val id: Int = 0,
    val label: String = "",
    @SerialName("merchant_name") val merchantName: String = "",
    val token: String = "",
    @SerialName("token_prefix") val tokenPrefix: String = "",
    @SerialName("app_name") val appName: String = "",
    val environment: String = "production",
    @SerialName("expires_at") val expiresAt: String? = null,
    @SerialName("last_used_at") val lastUsedAt: String? = null,
    @SerialName("request_count") val requestCount: Int = 0,
    @SerialName("success_count") val successCount: Int = 0,
    @SerialName("failure_count") val failureCount: Int = 0,
    @SerialName("last_error") val lastError: String? = null,
    @SerialName("webhook_url") val webhookUrl: String = "",
    @SerialName("callback_url") val callbackUrl: String = "",
    @SerialName("webhook_secret") val webhookSecret: String = "",
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("is_active") val isActive: Boolean = true,
)

@Serializable
data class DeveloperTokenEnvelope(val token: DeveloperTokenDto)

@Serializable
data class PaymentRequestDto(
    val id: Int = 0,
    val amount: Double = 0.0,
    val status: String = "pending",
    @SerialName("txn_code") val txnCode: String = "",
    @SerialName("payment_url") val paymentUrl: String? = null,
    @SerialName("guest_payment_url") val guestPaymentUrl: String? = null,
    val description: String = "",
    @SerialName("merchant_name") val merchantName: String = "",
    @SerialName("session_key") val sessionKey: String = "",
    @SerialName("payment_method") val paymentMethod: String? = null,
    @SerialName("refund_amount") val refundAmount: Double = 0.0,
    @SerialName("expires_at") val expiresAt: String? = null,
    @SerialName("paid_at") val paidAt: String? = null,
    @SerialName("created_at") val createdAt: String? = null,
)

@Serializable
data class TransferData(
    val transfer: JsonElement? = null,
    val recipient: UserDto? = null,
    @SerialName("new_balance") val newBalance: Double = 0.0,
    @SerialName("idempotency_key") val idempotencyKey: String? = null,
)

@Serializable
data class ResolveData(val recipient: RecipientDto)

@Serializable
data class RecipientDto(
    val type: String = "user",
    val id: Int? = null,
    val username: String? = null,
    @SerialName("display_name") val displayName: String? = null,
    @SerialName("account_number") val accountNumber: String? = null,
    @SerialName("card_type") val cardType: String? = null,
    @SerialName("card_number") val cardNumber: String? = null,
    @SerialName("holder_name") val holderName: String? = null,
)

@Serializable
data class PaymentData(
    val payment: JsonElement? = null,
    val recipient: RecipientDto? = null,
    @SerialName("new_balance") val newBalance: Double? = null,
)

@Serializable
data class ProductDto(
    val id: Int = 0,
    val name: String = "",
    val description: String = "",
    val price: Double = 0.0,
    val quantity: Int = 0,
    val category: String = "General",
    @SerialName("image_url") val imageUrl: String? = null,
    val seller: String? = null,
)

@Serializable
data class TicketDto(
    val id: Int = 0,
    val name: String = "",
    val description: String = "",
    val price: Double = 0.0,
)

@Serializable
data class VoucherDto(
    val id: Int = 0,
    val code: String = "",
    val amount: Double = 0.0,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("expires_at") val expiresAt: String? = null,
    @SerialName("is_redeemed") val isRedeemed: Boolean = false,
)

@Serializable
data class PiggyBankDto(
    val id: Int = 0,
    val name: String = "",
    @SerialName("target_amount") val targetAmount: Double = 0.0,
    val balance: Double = 0.0,
    @SerialName("target_date") val targetDate: String? = null,
)

@Serializable
data class AutopayDto(
    val id: Int = 0,
    val name: String = "",
    @SerialName("recipient_type") val recipientType: String = "",
    @SerialName("recipient_id") val recipientId: Int = 0,
    val amount: Double = 0.0,
    @SerialName("interval_days") val intervalDays: Int = 0,
    @SerialName("next_run") val nextRun: String? = null,
    val status: String = "active",
    @SerialName("source_type") val sourceType: String = "balance",
)

@Serializable
data class LoanTypeDto(
    val id: Int = 0,
    val name: String = "",
    val description: String = "",
    @SerialName("min_amount") val minAmount: Double = 0.0,
    @SerialName("max_amount") val maxAmount: Double = 0.0,
    @SerialName("interest_rate") val interestRate: Double = 0.0,
    @SerialName("term_type") val termType: String = "months",
)

@Serializable
data class LoanDto(
    val id: Int = 0,
    val amount: Double = 0.0,
    @SerialName("outstanding_balance") val outstandingBalance: Double = 0.0,
    val status: String = "active",
    @SerialName("total_paid") val totalPaid: Double = 0.0,
)

@Serializable
data class LoanApplicationDto(
    val id: Int = 0,
    @SerialName("loan_type_id") val loanTypeId: Int = 0,
    val amount: Double = 0.0,
    val status: String = "pending",
    @SerialName("credit_score") val creditScore: Int = 0,
)

@Serializable
data class LoansData(
    val types: List<LoanTypeDto> = emptyList(),
    val applications: List<LoanApplicationDto> = emptyList(),
    val loans: List<LoanDto> = emptyList(),
)

@Serializable
data class MessageResponse(val message: String = "")

@Serializable
data class ResetResponse(
    val reset: Boolean = false,
    val backup: String? = null,
    @SerialName("administrators_preserved") val administratorsPreserved: Int = 0,
)
