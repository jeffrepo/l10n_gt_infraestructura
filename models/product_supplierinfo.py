# -*- coding: utf-8 -*-

from odoo import models, fields, api
import xmlrpc.client

class ProductSupplierInfo(models.Model):
    _inherit = 'product.supplierinfo'
    
    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)

    def get_list_prices(self):
        """Obtener Listas de precios de proveedor de Odoo 15 que no han sido creados en esta base de datos"""
        try:
            # Listas de precio ya creadas y obtenidas de la versión 15 
            price_list_already_created = self.env['product.supplierinfo'].search([('old_id', '!=', False)]).mapped('old_id')
            
            # Obtener conexión
            company = self.env.company
            if not all([company.link, company.username, company.password, company.db]):
                raise models.ValidationError("Complete todos los datos de conexión: Link, Base de datos, Usuario y Contraseña")
            
            # Formatear URL
            link = company.link
            if not link.startswith(('http://', 'https://')):
                link = 'http://' + link
            
            # Autenticar
            common = xmlrpc.client.ServerProxy('{}/xmlrpc/2/common'.format(link))
            uid = common.authenticate(company.db, company.username, company.password, {})
            
            if not uid:
                raise models.ValidationError("Error de autenticación: Verifique usuario y contraseña")
            
            # Crear conexión a objetos
            models_proxy = xmlrpc.client.ServerProxy('{}/xmlrpc/2/object'.format(link))
            
            # Buscar listas de precio que NO están en price_list_already_created
            domain = [('id', 'not in', price_list_already_created)] if price_list_already_created else []
            
            # Campos a obtener
            fields_to_get = [
                'id', 'name', 'product_name', 'product_code', 'delay', 
                'date_start', 'price', 'min_qty', 'product_tmpl_id', 
                'company_id'
            ]
            
            list_prices_v15 = models_proxy.execute_kw(
                company.db, uid, company.password,
                'product.supplierinfo', 'search_read',
                [domain], 
                {'fields': fields_to_get}
            )
            
            created_count = 0
            error_count = 0
            print(f"Se encontraron {len(list_prices_v15)} listas de precios para importar\n")

            # Pre-cache de partners, productos y compañías para mejor performance
            partner_cache = self._prepare_partners_cache(list_prices_v15)
            product_cache = self._prepare_products_cache(list_prices_v15)
            company_cache = self._prepare_companies_cache(list_prices_v15, models_proxy, company, uid)

            for lst_price_v15 in list_prices_v15:
                print(f"Procesando lista de precio ID: {lst_price_v15['id']}")
                
                # Obtener partner del cache
                partner_id = False
                if lst_price_v15.get('name'):
                    partner_old_id = lst_price_v15['name'][0]
                    partner_id = partner_cache.get(partner_old_id, False)
                
                # Obtener producto del cache
                product_id = False
                if lst_price_v15.get('product_tmpl_id'):
                    product_old_id = lst_price_v15['product_tmpl_id'][0]
                    product_id = product_cache.get(product_old_id, False)
                
                # Obtener compañía del cache
                company_id = False
                if lst_price_v15.get('company_id'):
                    company_old_id = lst_price_v15['company_id'][0]
                    company_id = company_cache.get(company_old_id, False)
                
                # Preparar datos para crear la lista de precios
                list_price_vals = {
                    'partner_id': partner_id.id if partner_id else False,
                    'old_id': lst_price_v15['id'],
                    'product_name': lst_price_v15.get('product_name'),
                    'product_code': lst_price_v15.get('product_code'),
                    'delay': lst_price_v15.get('delay'),
                    'price': lst_price_v15.get('price'),
                    'min_qty': lst_price_v15.get('min_qty'),
                    'product_tmpl_id': product_id.id if product_id else False,
                    'company_id': company_id.id if company_id else False,
                }
                
                # Añadir fecha de inicio si existe
                if lst_price_v15.get('date_start'):
                    list_price_vals['date_start'] = lst_price_v15['date_start']
                
                try:
                    new_supplier_info = self.env['product.supplierinfo'].create(list_price_vals)
                    created_count += 1
                    print(f"✅ Lista de precio creada: {new_supplier_info.display_name} (ID: {new_supplier_info.id})")
                    
                    # Commit después de cada registro exitoso
                    self.env.cr.commit()
                    
                except Exception as create_error:
                    error_count += 1
                    print(f"❌ Error creando lista de precio ID {lst_price_v15['id']}: {str(create_error)}")
                    
                    # Intentar con valores mínimos si falla la creación completa
                    try:
                        minimal_vals = {
                            'partner_id': partner_id.id if partner_id else False,
                            'old_id': lst_price_v15['id'],
                            'delay': lst_price_v15.get('delay', 1),
                            'price': lst_price_v15.get('price', 0.0),
                            'min_qty': lst_price_v15.get('min_qty', 0.0),
                            'product_tmpl_id': product_id.id if product_id else False,
                        }
                        new_supplier_info = self.env['product.supplierinfo'].create(minimal_vals)
                        created_count += 1
                        print(f"✅ Lista de precio creada (mínima): {new_supplier_info.display_name}")
                        self.env.cr.commit()
                    except Exception as second_error:
                        print(f"❌ Error persistente creando lista de precio ID {lst_price_v15['id']}: {str(second_error)}")
                        continue

            # Resumen final
            summary = f"""
            📊 Resumen de importación:
            ✅ Listas de precio creadas exitosamente: {created_count}
            ❌ Errores: {error_count}
            📦 Total procesadas: {len(list_prices_v15)}
            """
            print(summary)
            
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Importación Completada',
                    'message': f'Se importaron {created_count} listas de precios. Errores: {error_count}',
                    'type': 'success' if error_count == 0 else 'warning',
                    'sticky': True,
                }
            }
            
        except xmlrpc.client.ProtocolError as e:
            raise models.ValidationError(f"Error de conexión: {e.errmsg}")
        except xmlrpc.client.Fault as e:
            raise models.ValidationError(f"Error del servidor Odoo 15: {e.faultString}")
        except Exception as e:
            raise models.ValidationError(f"Error al obtener listas de precio: {str(e)}")

    def _prepare_partners_cache(self, list_prices_v15):
        """Preparar cache de partners"""
        partner_cache = {}
        
        # Obtener partners únicos de las listas de precio
        partner_old_ids = set()
        for lst_price in list_prices_v15:
            if lst_price.get('name'):
                partner_old_ids.add(lst_price['name'][0])
        
        if not partner_old_ids:
            return partner_cache
        
        # Buscar partners existentes
        existing_partners = self.env['res.partner'].search([
            ('old_id', 'in', list(partner_old_ids))
        ])
        
        for partner in existing_partners:
            partner_cache[partner.old_id] = partner
        
        print(f"✅ Encontrados {len(partner_cache)} partners en cache")
        return partner_cache

    def _prepare_products_cache(self, list_prices_v15):
        """Preparar cache de productos"""
        product_cache = {}
        
        # Obtener productos únicos de las listas de precio
        product_old_ids = set()
        for lst_price in list_prices_v15:
            if lst_price.get('product_tmpl_id'):
                product_old_ids.add(lst_price['product_tmpl_id'][0])
        
        if not product_old_ids:
            return product_cache
        
        # Buscar productos existentes
        existing_products = self.env['product.template'].search([
            ('old_id', 'in', list(product_old_ids))
        ])
        
        for product in existing_products:
            product_cache[product.old_id] = product
        
        print(f"✅ Encontrados {len(product_cache)} productos en cache")
        return product_cache

    def _prepare_companies_cache(self, list_prices_v15, models_proxy, company, uid):
        """Preparar cache de compañías, creando las que no existan"""
        company_cache = {}
        
        # Obtener compañías únicas de las listas de precio
        company_old_ids = set()
        for lst_price in list_prices_v15:
            if lst_price.get('company_id'):
                company_old_ids.add(lst_price['company_id'][0])
        
        if not company_old_ids:
            return company_cache
        
        # Buscar compañías existentes
        existing_companies = self.env['res.company'].search([
            ('old_id', 'in', list(company_old_ids))
        ])
        
        for company_obj in existing_companies:
            company_cache[company_obj.old_id] = company_obj
        
        # Crear compañías que no existen
        missing_company_ids = company_old_ids - set(company_cache.keys())
        
        if missing_company_ids:
            print(f"Creando {len(missing_company_ids)} compañías faltantes...")
            
            # Obtener información de compañías desde Odoo 15
            companies_v15 = models_proxy.execute_kw(
                company.db, uid, company.password,
                'res.company', 'search_read',
                [[('id', 'in', list(missing_company_ids))]], 
                {'fields': ['id', 'name', 'phone', 'street', 'city', 'mobile', 'vat', 'website', 'email']}
            )
            
            for company_v15 in companies_v15:
                try:
                    new_company = self.env['res.company'].create({
                        'name': company_v15['name'],
                        'phone': company_v15.get('phone', ''),
                        'street': company_v15.get('street', ''),
                        'city': company_v15.get('city', ''),
                        'mobile': company_v15.get('mobile', ''),
                        'vat': company_v15.get('vat', ''),
                        'website': company_v15.get('website', ''),
                        'email': company_v15.get('email', ''),
                        'old_id': company_v15['id'],
                    })
                    company_cache[company_v15['id']] = new_company
                    print(f"✅ Compañía creada: {company_v15['name']}")
                    
                except Exception as e:
                    print(f"❌ Error creando compañía {company_v15['name']}: {str(e)}")
                    # Usar compañía actual por defecto
                    company_cache[company_v15['id']] = self.env.company
        
        print(f"✅ Total {len(company_cache)} compañías en cache")
        return company_cache