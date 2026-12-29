// URLs launched by this hotel's counter switcher keep ERPNext's own opening and sales workflow.
(() => {
    if (window.location.hostname !== 'sarawatpark-final.frappe.cloud') return;
    const counter = new URLSearchParams(window.location.search).get('sarawat_counter');
    if (counter !== 'grocery' && counter !== 'laundry') return;

    const page = frappe.pages['point-of-sale'];
    const loadNative = page.on_page_load;
    const refreshNative = page.refresh;
    const filled = new WeakSet();
    const blocked = new WeakSet();
    const assigned = new WeakMap();
    const wrongShift = __('لديك وردية مفتوحة في منفذ آخر. أغلقها من منفذها قبل فتح هذا المنفذ.');

    function stop(wrapper, message) {
        blocked.add(wrapper);
        if (!wrapper.page) frappe.ui.make_app_page({parent: wrapper, title: __('نقطة البيع'), single_column: true, hide_sidebar: true});
        $(wrapper).find('.layout-main-section').empty().append($('<p class="p-4">').text(message));
    }

    async function fillOpening(context) {
        const dialog = window.cur_dialog;
        if (!dialog?.fields_dict.company || !dialog.fields_dict.pos_profile || !dialog.fields_dict.balance_details) return;
        // This named dialog exists only while the native POS opening form is visible.
        if (dialog.title !== __('Create POS Opening Entry') || filled.has(dialog)) return;
        filled.add(dialog);
        const {company, pos_profile, balance_details} = dialog.fields_dict;
        // The native profile onchange populates each opening amount with zero. Use the saved
        // tender names with a blank count so the cashier can enter the actual balance, including 0.
        pos_profile.df.onchange = undefined;
        dialog.disable_primary_action();
        try {
            await company.set_value(context.company);
            await pos_profile.set_value(context.profile);
            if (company.get_value() !== context.company || pos_profile.get_value() !== context.profile) {
                throw new Error('POS profile could not be selected');
            }
        } catch {
            frappe.msgprint(__('تعذّر تحديد ملف المنفذ. حدّث الصفحة لإعادة المحاولة.'));
            return;
        }
        dialog.set_df_property('company', 'read_only', 1);
        dialog.set_df_property('pos_profile', 'read_only', 1);
        balance_details.df.cannot_add_rows = true;
        balance_details.df.cannot_delete_rows = true;
        balance_details.df.fields.find(field => field.fieldname === 'mode_of_payment').read_only = 1;
        balance_details.df.data = context.modes.map(mode_of_payment => ({mode_of_payment}));
        balance_details.grid.refresh();

        // Frappe v16 dialog currency controls may refresh value || null, losing a
        // typed zero. Record only real edits on this dialog's original row objects,
        // before the native change handler reformats the input. Never infer a zero
        // from static grid text, initial/default values, or an empty field.
        const entered = new WeakMap();
        const editedRow = event => {
            const input = event.target;
            if (!event.isTrusted || input?.dataset?.fieldname !== 'opening_amount') return;
            const gridRow = $(input.closest('.grid-row')).data('grid_row');
            const row = gridRow?.doc;
            if (row && gridRow.grid === balance_details.grid && balance_details.df.data.includes(row)) return gridRow;
        };
        balance_details.wrapper.addEventListener('keydown', event => {
            // If native refresh already hid a zero, Delete/Backspace on that
            // visibly empty field is still an explicit request to clear it.
            const gridRow = editedRow(event);
            if (gridRow && ['Delete', 'Backspace'].includes(event.key) && !String(event.target.value ?? '').trim()) {
                entered.set(gridRow.doc, null);
            }
        }, true);
        balance_details.wrapper.addEventListener('input', event => {
            const gridRow = editedRow(event);
            if (!gridRow) return;
            const row = gridRow.doc;
            const input = event.target;
            entered.set(row, null); // a cleared or invalid edit revokes an earlier entry
            const raw = String(input.value ?? '').trim();
            if (!raw) return;
            try {
                const field = gridRow.get_field('opening_amount');
                const format = field.get_number_format();
                const {decimal_str: decimal, group_sep: group} = get_number_format_info(format);
                const parts = decimal ? raw.split(decimal) : [raw];
                if (parts.length > 2 || (parts.length === 2 && !/^\d*$/.test(parts[1]))) return;
                const groups = group ? parts[0].split(group) : [parts[0]];
                if (groups.length === 1) {
                    if (!/^\d*$/.test(groups[0])) return;
                } else {
                    const indian = format === '#,##,###.##';
                    const firstGroup = indian ? /^\d{1,2}$/ : /^\d{1,3}$/;
                    const middleGroup = indian ? /^\d{2}$/ : /^\d{3}$/;
                    if (!firstGroup.test(groups[0]) || !/^\d{3}$/.test(groups.at(-1))
                            || groups.slice(1, -1).some(g => !middleGroup.test(g))) return;
                }
                const normalized = strip_number_groups(raw, format);
                if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(normalized)) return;
                const typed = Number(normalized);
                if (!Number.isFinite(typed) || typed < 0) return;
                if (typed === 0) {
                    if (parts.every(part => /^0+$/.test(part))) {
                        entered.set(row, 0);
                    }
                } else {
                    // Keep the existing native currency precision/parsing for a
                    // positive count; refuse stale or rounded-to-zero model values.
                    const amount = field.get_parsed_value(raw);
                    if (Number.isFinite(amount) && amount > 0) entered.set(row, amount);
                }
            } catch {
                // Unknown control/format is not evidence of an opening count.
            }
        }, true);

        const submitNative = dialog.primary_action;
        dialog.enable_primary_action();
        dialog.set_primary_action(__('تأكيد رصيد الافتتاح وفتح الوردية'), async values => {
            const rows = values.balance_details || [];
            if (values.company !== context.company || values.pos_profile !== context.profile
                    || rows.length !== context.modes.length || rows.some((row, i) => {
                if (row.mode_of_payment !== context.modes[i] || !entered.has(row)) return true;
                const count = entered.get(row);
                if (count === null) return true;
                const blank = row.opening_amount == null || String(row.opening_amount).trim() === '';
                // Only a genuinely typed zero may repair a missing native value.
                if (blank) return count !== 0;
                return !Number.isFinite(Number(row.opening_amount)) || Number(row.opening_amount) < 0
                    || Number(row.opening_amount) !== count;
            })) {
                frappe.msgprint(__('أدخل الرصيد الفعلي لكل طريقة دفع. اكتب 0 إذا لم يكن لها رصيد افتتاحي.'));
                return;
            }
            dialog.disable_primary_action();
            // Pass numeric zero to ERPNext only for a verified explicit zero.
            const nativeValues = {...values, balance_details: rows.map(row => entered.get(row) === 0
                ? {...row, opening_amount: 0} : row)};
            try { await submitNative.call(dialog, nativeValues); }
            finally { dialog.enable_primary_action(); }
        });
    }

    page.on_page_load = async function (wrapper) {
        try {
            const {message: context} = await frappe.call('kamra.sarawat_erp_counter.opening_context', {counter});
            if (!context?.allowed) {
                let reason = __('هذا المنفذ مخصص للكاشير المعيّن له. سجّل الدخول بحساب كاشير المنفذ.');
                if (context?.different_opening) reason = wrongShift;
                if (context?.inactive_outlet) reason = __('هذا المنفذ غير مفعّل في كمارا.');
                stop(wrapper, reason);
                return;
            }
            await frappe.require('point-of-sale.bundle.js');
            const proto = erpnext.PointOfSale.Controller.prototype;
            const prepareNative = proto.prepare_app_defaults;
            // A shift might open on a second device between the preflight and the native fetch.
            proto.prepare_app_defaults = function (opening, ...args) {
                const entry = assigned.get(this.page);
                if (entry && (opening?.pos_profile !== entry.context.profile || opening?.company !== entry.context.company)) {
                    stop(entry.wrapper, wrongShift);
                    return;
                }
                if (!entry) return prepareNative.call(this, opening, ...args);
                // ERPNext 16's POS initialization requests this single flag synchronously before its
                // first await. A counter cashier need not read the entire Stock Settings document.
                const getValue = frappe.db.get_value;
                frappe.db.get_value = function (doctype, name, field, ...rest) {
                    if (doctype === 'Stock Settings' && name === undefined && field === 'allow_negative_stock' && !rest.length) {
                        return Promise.resolve({message: {allow_negative_stock: entry.context.allow_negative_stock}});
                    }
                    return getValue.call(this, doctype, name, field, ...rest);
                };
                try { return prepareNative.call(this, opening, ...args); }
                finally { frappe.db.get_value = getValue; }
            };
            $(document).off('frappe.ui.Dialog:shown.sarawatNativeCounter')
                .on('frappe.ui.Dialog:shown.sarawatNativeCounter', () => {
                    if (frappe.get_route()[0] === 'point-of-sale' && !blocked.has(wrapper)) fillOpening(context);
                });
            loadNative.call(this, wrapper);
            assigned.set(wrapper.page, {wrapper, context});
        } catch {
            stop(wrapper, __('تعذّر تحميل إعدادات منفذ البيع. حدّث الصفحة لإعادة المحاولة.'));
        }
    };
    page.refresh = function (wrapper) {
        if (!blocked.has(wrapper) && wrapper.pos) return refreshNative.call(this, wrapper);
    };
})();
