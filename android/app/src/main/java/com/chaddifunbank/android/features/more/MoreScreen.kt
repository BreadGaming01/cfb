package com.chaddifunbank.android.features.more

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AdminPanelSettings
import androidx.compose.material.icons.outlined.AccountBalanceWallet
import androidx.compose.material.icons.outlined.Badge
import androidx.compose.material.icons.outlined.Movie
import androidx.compose.material.icons.outlined.Payments
import androidx.compose.material.icons.outlined.School
import androidx.compose.material.icons.outlined.ShoppingCart
import androidx.compose.material.icons.outlined.ShowChart
import androidx.compose.material.icons.outlined.SportsEsports
import androidx.compose.material.icons.outlined.Work
import androidx.compose.material.icons.outlined.Chat
import androidx.compose.material.icons.outlined.ConfirmationNumber
import androidx.compose.material.icons.outlined.DeveloperMode
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.LocalMall
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Savings
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.ShoppingBag
import androidx.compose.material.icons.outlined.Sync
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.core.formatMoney
import com.chaddifunbank.android.ui.components.ActionTile
import com.chaddifunbank.android.ui.components.CfbButton
import com.chaddifunbank.android.ui.components.CfbTopBar
import com.chaddifunbank.android.ui.components.ConfirmDialog
import com.chaddifunbank.android.ui.theme.CfbCyan
import com.chaddifunbank.android.ui.theme.CfbMint

@Composable
fun MoreScreen(
    viewModel: AppViewModel,
    onOpenAccounts: () -> Unit,
    onOpenNotices: () -> Unit,
    onOpenMessages: () -> Unit,
    onOpenDeveloper: () -> Unit,
    onOpenAdmin: () -> Unit,
    onOpenCatalog: (String) -> Unit,
    onOpenSettings: () -> Unit,
    onOpenProfile: () -> Unit,
    onOpenStocks: () -> Unit,
    onOpenCourses: () -> Unit,
    onOpenMovies: () -> Unit,
    onOpenGames: () -> Unit,
    onOpenEmployment: () -> Unit,
    onOpenCart: () -> Unit,
    onOpenIdentity: () -> Unit,
    onOpenPaymentApi: () -> Unit,
    onOpenAdminPlatform: () -> Unit,
    onLoggedOut: () -> Unit,
) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    var confirmLogout by remember { mutableStateOf(false) }
    val user = session.user

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("More")
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
        ) {
            Card(
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                shape = RoundedCornerShape(22.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row(Modifier.padding(18.dp), verticalAlignment = Alignment.CenterVertically) {
                    androidx.compose.foundation.layout.Box(
                        Modifier.padding(end = 12.dp)
                    ) {
                        com.chaddifunbank.android.ui.components.CfbBrandMark(Modifier.padding(2.dp))
                    }
                    Column(Modifier.weight(1f)) {
                        Text(user?.fullName?.ifBlank { user.username } ?: "Guest",
                            style = MaterialTheme.typography.titleLarge)
                        Text(user?.email ?: "Not signed in",
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            style = MaterialTheme.typography.bodySmall)
                        Text("Balance ${formatMoney(user?.balance)}",
                            color = CfbMint, style = MaterialTheme.typography.bodyMedium)
                    }
                    if (user?.isAdmin == true) {
                        Text("ADMIN", color = CfbCyan,
                            style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
            ActionTile(Icons.Outlined.AccountBalanceWallet, "Accounts & passbook",
                "Account numbers, IFSC, PDF statement", onOpenAccounts)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Notifications, "Notices",
                "Messages from the bank", onOpenNotices)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Chat, "Messages",
                "Private conversations with other customers", onOpenMessages)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.LocalMall, "Marketplace",
                "Buy products from other users", { onOpenCatalog("products") })
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Event, "Tickets",
                "Events and entry passes", { onOpenCatalog("tickets") })
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.ConfirmationNumber, "Vouchers",
                "Redeem and manage gift vouchers", { onOpenCatalog("vouchers") })
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.ShoppingBag, "Loans",
                "Loan products, applications, repayments", { onOpenCatalog("loans") })
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Savings, "Piggy banks",
                "Savings goals and round-ups", { onOpenCatalog("savings") })
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Sync, "Autopay",
                "Recurring transfers you control", { onOpenCatalog("autopay") })
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.ShowChart, "Stock market",
                "Companies, shares, portfolio and sell orders", onOpenStocks)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.School, "Courses",
                "Learn finance and publish your own course", onOpenCourses)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Movie, "Movies",
                "Showtimes, seats, snacks and bookings", onOpenMovies)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.SportsEsports, "Games",
                "Casino, skill games, trivia and daily spin", onOpenGames)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Work, "Jobs & payroll",
                "Apply for jobs, contracts and salary", onOpenEmployment)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.ShoppingCart, "Shopping cart",
                "Checkout marketplace products", onOpenCart)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Badge, "Identity card",
                "Your Lania identity card and PDF", onOpenIdentity)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Payments, "Payment API",
                "Create, verify and pay merchant requests", onOpenPaymentApi)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.DeveloperMode, "Developer",
                "API keys and merchant payments", onOpenDeveloper)
            if (user?.isAdmin == true) {
                Spacer(Modifier.height(8.dp))
                ActionTile(Icons.Outlined.AdminPanelSettings, "Administrator console",
                    "Users, balances, cards, hidden money, reset", onOpenAdmin)
                Spacer(Modifier.height(8.dp))
                ActionTile(Icons.Outlined.AdminPanelSettings, "Admin operations",
                    "Cards, identity issuance and bulk accounts", onOpenAdminPlatform)
            }
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Person, "Profile",
                "Name, contact details, password", onOpenProfile)
            Spacer(Modifier.height(8.dp))
            ActionTile(Icons.Outlined.Settings, "Settings",
                "Server address and session", onOpenSettings)
            Spacer(Modifier.height(16.dp))
            CfbButton("Sign out", { confirmLogout = true })
            Spacer(Modifier.height(12.dp))
            Text(
                "CFB Android · BRAD · Republic of Lania",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(28.dp))
        }
    }

    if (confirmLogout) {
        ConfirmDialog(
            title = "Sign out?",
            message = "Your session cookie will be cleared from this device.",
            confirmLabel = "Sign out",
            onConfirm = {
                confirmLogout = false
                viewModel.logout { onLoggedOut() }
            },
            onDismiss = { confirmLogout = false },
        )
    }
}
