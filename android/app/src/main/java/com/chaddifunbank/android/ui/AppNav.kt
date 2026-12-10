package com.chaddifunbank.android.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CreditCard
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Menu
import androidx.compose.material.icons.outlined.ReceiptLong
import androidx.compose.material.icons.outlined.SwapHoriz
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import com.chaddifunbank.android.core.AppViewModel
import com.chaddifunbank.android.features.accounts.AccountsScreen
import com.chaddifunbank.android.features.activity.ActivityScreen
import com.chaddifunbank.android.features.admin.AdminScreen
import com.chaddifunbank.android.features.auth.LoginScreen
import com.chaddifunbank.android.features.auth.RegisterScreen
import com.chaddifunbank.android.features.auth.ServerSetupScreen
import com.chaddifunbank.android.features.cards.CardDetailScreen
import com.chaddifunbank.android.features.cards.CardsScreen
import com.chaddifunbank.android.features.catalog.CatalogScreen
import com.chaddifunbank.android.features.chat.ChatScreen
import com.chaddifunbank.android.features.chat.ConversationsScreen
import com.chaddifunbank.android.features.dashboard.DashboardScreen
import com.chaddifunbank.android.features.developer.DeveloperScreen
import com.chaddifunbank.android.features.more.MoreScreen
import com.chaddifunbank.android.features.notices.NoticesScreen
import com.chaddifunbank.android.features.payments.PaymentsScreen
import com.chaddifunbank.android.features.platform.AdminPlatformScreen
import com.chaddifunbank.android.features.platform.CartScreen
import com.chaddifunbank.android.features.platform.CoursesScreen
import com.chaddifunbank.android.features.platform.EmploymentScreen
import com.chaddifunbank.android.features.platform.GamesScreen
import com.chaddifunbank.android.features.platform.IdentityScreen
import com.chaddifunbank.android.features.platform.MoviesScreen
import com.chaddifunbank.android.features.platform.PaymentApiScreen
import com.chaddifunbank.android.features.platform.StocksScreen
import com.chaddifunbank.android.features.profile.ProfileScreen
import com.chaddifunbank.android.features.qr.QrScannerScreen
import com.chaddifunbank.android.features.settings.SettingsScreen
import com.chaddifunbank.android.ui.components.CfbBrandMark
import com.chaddifunbank.android.ui.theme.CfbCyan

@Composable
fun AppNavHost(viewModel: AppViewModel) {
    val state = viewModel.state.collectAsStateWithLifecycle().value
    val nav = rememberNavController()

    LaunchedEffect(state.initialized, state.user?.id, state.serverUrl) {
        if (!state.initialized) return@LaunchedEffect
        val target = when {
            state.serverUrl.isBlank() -> "setup"
            state.user == null -> "login"
            else -> "main"
        }
        val current = nav.currentBackStackEntry?.destination?.route
        val authRoutes = setOf("splash", "setup", "login", "register")
        val shouldRedirect = when (target) {
            "main" -> current == null || current in authRoutes
            "login" -> current == null || current == "splash" || current == "setup" ||
                current == "register" || current == "main"
            "setup" -> current == null || current == "splash"
            else -> false
        }
        if (shouldRedirect) {
            nav.navigate(target) {
                popUpTo("splash") { inclusive = true }
                launchSingleTop = true
            }
        }
    }

    NavHost(navController = nav, startDestination = "splash") {
        composable("splash") { SplashScreen() }
        composable("setup") {
            ServerSetupScreen(viewModel) {
                nav.navigate("login") { popUpTo("setup") { inclusive = true } }
            }
        }
        composable("login") {
            LoginScreen(
                viewModel = viewModel,
                onLoggedIn = {
                    nav.navigate("main") {
                        popUpTo("login") { inclusive = true }
                        launchSingleTop = true
                    }
                },
                onRegister = { nav.navigate("register") },
                onChangeServer = { nav.navigate("setup") },
            )
        }
        composable("register") {
            RegisterScreen(
                viewModel = viewModel,
                onRegistered = {
                    nav.navigate("login") {
                        popUpTo("register") { inclusive = true }
                    }
                },
                onBack = { nav.popBackStack() },
            )
        }
        composable("main") {
            MainScaffold(
                viewModel = viewModel,
                onOpenAccounts = { nav.navigate("accounts") },
                onOpenActivity = { nav.navigate("activity") },
                onOpenNotices = { nav.navigate("notices") },
                onOpenMessages = { nav.navigate("conversations") },
                onOpenDeveloper = { nav.navigate("developer") },
                onOpenAdmin = { nav.navigate("admin") },
                onOpenCatalog = { kind -> nav.navigate("catalog/$kind") },
                onOpenSettings = { nav.navigate("settings") },
                onOpenProfile = { nav.navigate("profile") },
                onOpenStocks = { nav.navigate("stocks") },
                onOpenCourses = { nav.navigate("courses") },
                onOpenMovies = { nav.navigate("movies") },
                onOpenGames = { nav.navigate("games") },
                onOpenEmployment = { nav.navigate("employment") },
                onOpenCart = { nav.navigate("cart") },
                onOpenIdentity = { nav.navigate("identity") },
                onOpenPaymentApi = { nav.navigate("payment-api") },
                onOpenAdminPlatform = { nav.navigate("admin-platform") },
                onOpenCard = { id, type -> nav.navigate("card/$id/$type") },
                onScan = { nav.navigate("scanner") },
                onLoggedOut = { nav.navigate("login") { popUpTo("main") { inclusive = true } } },
            )
        }
        composable("accounts") { AccountsScreen(viewModel) { nav.popBackStack() } }
        composable("activity") { ActivityScreen(viewModel) { nav.popBackStack() } }
        composable("notices") { NoticesScreen(viewModel) { nav.popBackStack() } }
        composable("conversations") {
            ConversationsScreen(viewModel, { nav.popBackStack() }) { userId ->
                nav.navigate("chat/$userId")
            }
        }
        composable(
            "chat/{userId}",
            arguments = listOf(navArgument("userId") { type = NavType.IntType }),
        ) { entry ->
            ChatScreen(viewModel, entry.arguments?.getInt("userId") ?: 0) { nav.popBackStack() }
        }
        composable("developer") { DeveloperScreen(viewModel) { nav.popBackStack() } }
        composable("admin") { AdminScreen(viewModel) { nav.popBackStack() } }
        composable("settings") {
            SettingsScreen(
                viewModel,
                onBack = { nav.popBackStack() },
                onServerChanged = {
                    nav.navigate("login") {
                        popUpTo("main") { inclusive = true }
                    }
                },
                onLoggedOut = {
                    nav.navigate("login") {
                        popUpTo("main") { inclusive = true }
                    }
                },
            )
        }
        composable("profile") { ProfileScreen(viewModel) { nav.popBackStack() } }
        composable("stocks") { StocksScreen(viewModel) { nav.popBackStack() } }
        composable("courses") { CoursesScreen(viewModel) { nav.popBackStack() } }
        composable("movies") { MoviesScreen(viewModel) { nav.popBackStack() } }
        composable("games") { GamesScreen(viewModel) { nav.popBackStack() } }
        composable("employment") { EmploymentScreen(viewModel) { nav.popBackStack() } }
        composable("cart") { CartScreen(viewModel) { nav.popBackStack() } }
        composable("identity") { IdentityScreen(viewModel) { nav.popBackStack() } }
        composable("payment-api") { PaymentApiScreen(viewModel) { nav.popBackStack() } }
        composable("admin-platform") { AdminPlatformScreen(viewModel) { nav.popBackStack() } }
        composable(
            "card/{cardId}/{cardType}",
            arguments = listOf(
                navArgument("cardId") { type = NavType.IntType },
                navArgument("cardType") { type = NavType.StringType },
            ),
        ) { entry ->
            CardDetailScreen(
                viewModel,
                entry.arguments?.getInt("cardId") ?: 0,
                entry.arguments?.getString("cardType") ?: "debit",
            ) { nav.popBackStack() }
        }
        composable(
            "catalog/{kind}",
            arguments = listOf(navArgument("kind") { type = NavType.StringType }),
        ) { entry ->
            CatalogScreen(viewModel, entry.arguments?.getString("kind") ?: "products") {
                nav.popBackStack()
            }
        }
        composable("pay") {
            PaymentsScreen(viewModel, { nav.popBackStack() }, { nav.navigate("scanner") })
        }
        composable("scanner") {
            QrScannerScreen(
                onBack = { nav.popBackStack() },
                onScanned = { value ->
                    viewModel.setPendingQr(value)
                    nav.popBackStack()
                    nav.navigate("pay") { launchSingleTop = true }
                },
            )
        }
    }
}

@Composable
private fun SplashScreen() {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            CfbBrandMark(Modifier.padding(4.dp))
            androidx.compose.foundation.layout.Spacer(Modifier.padding(10.dp))
            Text("Chaddi Fun Bank", style = MaterialTheme.typography.headlineMedium)
            Text("Republic of Lania", color = MaterialTheme.colorScheme.onSurfaceVariant)
            androidx.compose.foundation.layout.Spacer(Modifier.padding(18.dp))
            CircularProgressIndicator(color = CfbCyan)
        }
    }
}

@Composable
private fun MainScaffold(
    viewModel: AppViewModel,
    onOpenAccounts: () -> Unit,
    onOpenActivity: () -> Unit,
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
    onOpenCard: (Int, String) -> Unit,
    onScan: () -> Unit,
    onLoggedOut: () -> Unit,
) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    Scaffold(
        bottomBar = {
            NavigationBar {
                NavigationItem(Icons.Outlined.Home, "Home", tab == 0) { tab = 0 }
                NavigationItem(Icons.Outlined.CreditCard, "Cards", tab == 1) { tab = 1 }
                NavigationItem(Icons.Outlined.SwapHoriz, "Pay", tab == 2) { tab = 2 }
                NavigationItem(Icons.Outlined.ReceiptLong, "Activity", tab == 3) { tab = 3 }
                NavigationItem(Icons.Outlined.Menu, "More", tab == 4) { tab = 4 }
            }
        },
    ) { padding ->
        Box(Modifier.fillMaxSize().padding(padding)) {
            when (tab) {
                0 -> DashboardScreen(
                    viewModel = viewModel,
                    onOpenCards = { tab = 1 },
                    onOpenPay = { tab = 2 },
                    onOpenScan = onScan,
                    onOpenActivity = { tab = 3 },
                    onOpenNotices = onOpenNotices,
                    onOpenAdmin = onOpenAdmin,
                )
                1 -> CardsScreen(viewModel, onBack = { tab = 0 }, onOpenCard = onOpenCard)
                2 -> PaymentsScreen(viewModel, onBack = { tab = 0 }, onScan = onScan)
                3 -> ActivityScreen(viewModel, onBack = { tab = 0 })
                else -> MoreScreen(
                    viewModel = viewModel,
                    onOpenAccounts = onOpenAccounts,
                    onOpenNotices = onOpenNotices,
                    onOpenMessages = onOpenMessages,
                    onOpenDeveloper = onOpenDeveloper,
                    onOpenAdmin = onOpenAdmin,
                    onOpenCatalog = onOpenCatalog,
                    onOpenSettings = onOpenSettings,
                    onOpenProfile = onOpenProfile,
                    onOpenStocks = onOpenStocks,
                    onOpenCourses = onOpenCourses,
                    onOpenMovies = onOpenMovies,
                    onOpenGames = onOpenGames,
                    onOpenEmployment = onOpenEmployment,
                    onOpenCart = onOpenCart,
                    onOpenIdentity = onOpenIdentity,
                    onOpenPaymentApi = onOpenPaymentApi,
                    onOpenAdminPlatform = onOpenAdminPlatform,
                    onLoggedOut = onLoggedOut,
                )
            }
        }
    }
}

@Composable
private fun RowScope.NavigationItem(icon: ImageVector, label: String, selected: Boolean, onClick: () -> Unit) {
    NavigationBarItem(
        selected = selected,
        onClick = onClick,
        icon = { Icon(icon, contentDescription = label) },
        label = { Text(label) },
    )
}
