<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="initError" class="error">{{ initError }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="budget-row">
          <label for="budget-slider" class="budget-label">{{ t('restocking.budgetSlider') }}</label>
          <span class="budget-value">{{ money(budget) }}</span>
        </div>
        <input
          id="budget-slider"
          v-model.number="budget"
          type="range"
          class="budget-slider"
          min="0"
          :max="sliderMax"
          step="100"
        />
        <div class="budget-scale">
          <span>{{ money(0) }}</span>
          <span>{{ money(sliderMax) }}</span>
        </div>
        <p class="budget-hint">{{ t('restocking.totalNeeded', { amount: money(totalNeededCost) }) }}</p>
      </div>

      <div v-if="error" class="error">{{ error }}</div>

      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ money(budget) }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.plannedSpend') }}</div>
          <div class="stat-value">{{ money(plan.total_cost) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ money(plan.remaining_budget) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.itemsRecommended') }}</div>
          <div class="stat-value">{{ plan.items.length }}</div>
        </div>
      </div>

      <div v-if="orderResult" class="card confirmation">
        <strong>{{ t('restocking.orderPlaced') }}</strong>
        <p>
          {{ t('restocking.orderSummary', {
            number: orderResult.order_number,
            days: orderResult.lead_time_days,
            date: formatDate(orderResult.expected_delivery)
          }) }}
        </p>
        <router-link to="/orders" class="confirmation-link">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="orderError" class="error">{{ orderError }}</div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ plan.items.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="!canSubmit"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placingOrder') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="plan.items.length === 0" class="empty-state">{{ t('restocking.noItems') }}</div>
        <div v-else class="table-container" :class="{ stale: planStale }">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in plan.items" :key="item.item_sku">
                <td><strong>{{ translateProductName(item.item_name) }}</strong></td>
                <td>{{ item.item_sku }}</td>
                <td>
                  <span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span>
                </td>
                <td class="num">{{ item.quantity.toLocaleString() }}</td>
                <td class="num">{{ money(item.unit_cost) }}</td>
                <td class="num"><strong>{{ money(item.line_total) }}</strong></td>
                <td class="num">{{ t('orders.leadTimeDays', { count: item.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency } from '../utils/currency'

const DEBOUNCE_MS = 250

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

    const loading = ref(true)
    const initError = ref(null)
    const error = ref(null)

    const totalNeededCost = ref(0)
    const sliderMax = ref(100)
    const budget = ref(0)
    const plan = ref({ items: [], total_cost: 0, remaining_budget: 0 })

    // True from the moment the slider moves until the matching response arrives,
    // so the user cannot order a plan that no longer matches the slider.
    const planStale = ref(false)
    const submitting = ref(false)
    const orderResult = ref(null)
    const orderError = ref(null)

    let debounceTimer = null
    let requestCounter = 0

    // Amounts are USD internally; convert only at display time
    const money = (amount) => formatCurrency(amount || 0, currentCurrency.value)

    const formatDate = (dateString) => {
      const date = new Date(dateString)
      if (isNaN(date.getTime())) return dateString
      return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric'
      })
    }

    const canSubmit = computed(
      () => plan.value.items.length > 0 && !submitting.value && !planStale.value
    )

    // Fetch the plan for the current budget. Each call gets an id; only the latest
    // call may write its result, so fast slider moves never show an older response.
    const loadPlan = async () => {
      const requestId = ++requestCounter
      try {
        const result = await api.getRestockingRecommendations(budget.value)
        if (requestId !== requestCounter) return
        plan.value = result
        error.value = null
        planStale.value = false
      } catch (err) {
        if (requestId !== requestCounter) return
        error.value = t('restocking.loadFailed') + ': ' + err.message
        console.error('Restocking load error:', err)
        // Keep the old plan visible but not orderable
      }
    }

    watch(budget, () => {
      planStale.value = true
      clearTimeout(debounceTimer)
      debounceTimer = setTimeout(loadPlan, DEBOUNCE_MS)
    })

    const init = async () => {
      try {
        // budget=0 returns no items but still reports the cost of covering every gap
        const baseline = await api.getRestockingRecommendations(0)
        totalNeededCost.value = baseline.total_needed_cost
        sliderMax.value = Math.max(100, Math.ceil(baseline.total_needed_cost / 100) * 100)
        // Setting budget triggers the watcher, which fetches the initial plan after the debounce
        const initial = Math.round(sliderMax.value / 2 / 100) * 100
        plan.value = baseline
        budget.value = initial
      } catch (err) {
        initError.value = t('restocking.loadFailed') + ': ' + err.message
        console.error('Restocking init error:', err)
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (!canSubmit.value) return
      submitting.value = true
      orderError.value = null
      orderResult.value = null
      try {
        // Only sku and quantity are sent; the server owns prices and lead times
        const items = plan.value.items.map(i => ({ item_sku: i.item_sku, quantity: i.quantity }))
        orderResult.value = await api.createRestockingOrder(items)
      } catch (err) {
        // Plan is left untouched so the user can retry
        orderError.value = t('restocking.orderFailed') + ': ' + (err.response?.data?.detail?.[0]?.msg || err.response?.data?.detail || err.message)
        console.error('Place order error:', err)
      } finally {
        submitting.value = false
      }
    }

    onMounted(init)
    onBeforeUnmount(() => {
      clearTimeout(debounceTimer)
      // Invalidate any in-flight request
      requestCounter++
    })

    return {
      t,
      loading,
      initError,
      error,
      totalNeededCost,
      sliderMax,
      budget,
      plan,
      planStale,
      submitting,
      orderResult,
      orderError,
      canSubmit,
      money,
      formatDate,
      placeOrder,
      translateProductName
    }
  }
}
</script>

<style scoped>
.budget-card {
  margin-bottom: 1.5rem;
  padding: 1.25rem 1.5rem;
}

.budget-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.75rem;
}

.budget-label {
  font-weight: 600;
  color: #0f172a;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-slider {
  width: 100%;
  accent-color: #3b82f6;
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: #64748b;
}

.budget-hint {
  margin: 0.75rem 0 0;
  font-size: 0.875rem;
  color: #64748b;
}

.confirmation {
  margin-bottom: 1.5rem;
  padding: 1rem 1.5rem;
  border-left: 4px solid #22c55e;
  color: #0f172a;
}

.confirmation p {
  margin: 0.25rem 0 0.5rem;
  color: #64748b;
}

.confirmation-link {
  color: #3b82f6;
  font-weight: 500;
}

.place-order-btn {
  padding: 0.5rem 1.25rem;
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  font-weight: 500;
  cursor: pointer;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.stale {
  opacity: 0.6;
}

.num {
  text-align: right;
}
</style>
